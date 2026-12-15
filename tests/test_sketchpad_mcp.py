"""End-to-end unit, security, state-machine, fallback HTTP, and stdio tests for Sketchpad MCP."""

from __future__ import annotations

import base64
import http.client
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SKETCHPAD_DIR = Path(__file__).resolve().parents[1]
if str(SKETCHPAD_DIR) not in sys.path:
    sys.path.insert(0, str(SKETCHPAD_DIR))

import render as sk_render  # noqa: E402
import schema as sk_schema  # noqa: E402
import sketchpad_mcp as sk_mcp  # noqa: E402
import store as sk_store  # noqa: E402
import vector_io as sk_io  # noqa: E402


def _make_sample_vector(num_frames: int = 3, fps: int = 12) -> dict:
    frames = []
    for i in range(num_frames):
        offset = i * 90
        frames.append({
            "strokes": [
                {"channel": "base", "erase": False, "width": 3.5, "points": [[100 + offset, 250], [160 + offset, 250]]},
                {"channel": "path", "erase": False, "width": 3.5, "points": [[120 + offset, 200], [220 + offset, 120]]},
                {"channel": "vfx", "erase": False, "width": 3.5, "points": [[220 + offset, 120], [240 + offset, 100]]},
            ]
        })
    return {"canvas_w": 800, "canvas_h": 500, "fps": fps, "frames": frames}


def _rpc_roundtrip(server: sk_mcp.SketchpadMcpServer, messages: list[dict | bytes], content_length: bool) -> list[dict]:
    buf = io.BytesIO()
    for m in messages:
        raw = m if isinstance(m, bytes) else json.dumps(m).encode("utf-8")
        buf.write((f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw) if content_length else (raw + b"\n"))
    buf.seek(0)
    out = io.BytesIO()
    sk_mcp.serve_stdio(server, in_stream=buf, out_stream=out)
    out.seek(0)
    responses: list[dict] = []
    if content_length:
        while True:
            line = out.readline()
            if not line:
                break
            length = int(line.split(b":", 1)[1].strip())
            out.readline()
            responses.append(json.loads(out.read(length).decode("utf-8")))
    else:
        responses = [json.loads(line.decode("utf-8")) for line in out.readlines() if line.strip()]
    return responses


class SketchpadStoreAndRenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = sk_store.SketchStore(data_dir=self.root / "data")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_version_history_and_catalog_search(self) -> None:
        ref = self.root / "ref.png"
        Image.new("RGB", (320, 200), (40, 80, 120)).save(ref)
        rec1, _ = self.store.create_or_reopen(project="valteris", context="sword slash", reference_image_path=str(ref), fps=12)
        self.assertEqual(rec1["version"], 1)
        self.assertTrue(Path(rec1["ref_path"]).is_file())
        ref_url = sk_io.encode_ref_preview_data_url(rec1["ref_path"])
        self.assertTrue(ref_url.startswith("data:image/"))
        self.assertLess(len(ref_url), 500_000)

        self.store.save_vector(rec1["id"], _make_sample_vector(3, 12), submitted=True)
        self.assertEqual(len(self.store.list_inbox()), 1)

        cat = self.store.catalog_sketch(
            rec1["id"], title="Overhead slash arc", project="valteris", category="animation",
            tags=["sword", "arc"], summary="3-frame diagonal overhead slash", frame_summaries=["windup", "swing", "followthrough"],
        )
        self.assertEqual(cat["catalog_status"], "cataloged")
        self.assertEqual(len(self.store.list_inbox()), 0)

        hits = self.store.search_sketches(query="diagonal", project="valteris", category="animation")
        self.assertEqual([h["id"] for h in hits], [rec1["id"]])

        rec2, vec2 = self.store.create_or_reopen(sketch_id=rec1["id"])
        self.assertEqual(rec2["version"], 2)
        self.assertEqual(rec2["parent_id"], rec1["id"])
        self.assertEqual(len(vec2["frames"]), 3)
        self.assertTrue(Path(rec2["ref_path"]).is_file())
        self.assertEqual([h["id"] for h in self.store.get_history(rec2["id"])], [rec1["id"], rec2["id"]])

    def test_security_validation_rejects_bad_ids_refs_nan_and_bombs(self) -> None:
        with self.assertRaises(ValueError):
            self.store.get_sketch("../evil")
        bad_txt = self.root / "note.txt"
        bad_txt.write_text("not an image", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.create_or_reopen(reference_image_path=str(bad_txt))
        with self.assertRaises(ValueError):
            self.store.create_or_reopen(reference_image_path=str(self.root / "missing.png"))

        dirty = {
            "canvas_w": True, "canvas_h": "bad", "fps": "nope",
            "frames": [{"strokes": [{"channel": "base", "width": float("nan"), "points": [[float("nan"), 10], [float("inf"), 20], [-50, 9999], [100, 200]]}]}],
        }
        clean = sk_io.sanitize_vector(dirty)
        self.assertEqual((clean["canvas_w"], clean["canvas_h"], clean["fps"]), (800, 500, 8))
        self.assertEqual(clean["frames"][0]["strokes"][0]["points"], [[0.0, 500.0], [100.0, 200.0]])
        self.assertEqual(clean["frames"][0]["strokes"][0]["width"], 3.5)

        class _FakeHugeImg:
            size = (10000, 5000)

        with self.assertRaises(ValueError):
            sk_io.verify_image_pixels(_FakeHugeImg())  # type: ignore[arg-type]

    def test_adaptive_contact_sheet_and_eraser_alpha(self) -> None:
        ref = self.root / "underlay.png"
        Image.new("RGB", (400, 250), (100, 140, 180)).save(ref)
        for count in (1, 2, 4, 6, 9):
            png = sk_render.render_contact_sheet(_make_sample_vector(count, 8), ref_image_path=str(ref), context="long context " * 8)
            with Image.open(io.BytesIO(png)) as im:
                self.assertEqual(im.format, "PNG")
                self.assertGreater(im.width, 200)

        vec_erase = {
            "canvas_w": 400, "canvas_h": 250, "fps": 8,
            "frames": [{"strokes": [
                {"channel": "vfx", "erase": False, "width": 24.0, "points": [[100, 125], [300, 125]]},
                {"channel": "vfx", "erase": True, "width": 32.0, "points": [[180, 125], [220, 125]]},
            ]}],
        }
        tile = sk_render._render_single_frame(vec_erase["frames"][0], 400, 250, 400, 250)
        self.assertEqual(tile.getpixel((200, 125)), sk_render.PAPER_BG)
        self.assertEqual(tile.getpixel((120, 125)), sk_render.CHANNEL_PALETTE["vfx"])
        self.assertGreater(len(sk_render._smooth_polyline([(0.0, 0.0), (50.0, 100.0), (100.0, 0.0)])), 3)


class SketchpadMcpProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.server = sk_mcp.SketchpadMcpServer(data_dir=Path(self._tmp.name) / "data", auto_launch_window=False)

    def tearDown(self) -> None:
        self.server.close()
        self._tmp.cleanup()

    def test_state_immutability_blank_submit_ref_paste_and_max_edge(self) -> None:
        sid = self.server.handle_tool_call("sketch_open", {"project": "demo", "context": "guard"})["structuredContent"]["sketch_id"]
        with self.assertRaises(ValueError):
            self.server.handle_tool_call("_sketch_submit", {"sketch_id": sid, "vector": sk_io.default_vector()})

        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (20, 60, 120)).save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        self.server.handle_tool_call("_sketch_autosave", {"sketch_id": sid, "ref_data_url": data_url})
        self.assertTrue(self.server.handle_tool_call("_sketch_state", {"sketch_id": sid})["structuredContent"]["ref_data_url"].startswith("data:image/"))
        self.server.handle_tool_call("_sketch_autosave", {"sketch_id": sid, "clear_ref": True})
        self.assertEqual(self.server.handle_tool_call("_sketch_state", {"sketch_id": sid})["structuredContent"]["ref_data_url"], "")

        vec = _make_sample_vector(2, 12)
        self.server.handle_tool_call("_sketch_submit", {"sketch_id": sid, "vector": vec})
        with self.assertRaises(ValueError):
            self.server.handle_tool_call("_sketch_autosave", {"sketch_id": sid, "vector": _make_sample_vector(1, 8)})
        with self.assertRaises(ValueError):
            self.server.handle_tool_call("_sketch_submit", {"sketch_id": sid, "vector": vec})
        self.assertEqual(len(self.server.store.load_vector(sid)["frames"]), 2)

        small_read = self.server.handle_tool_call("sketch_read", {"sketch_id": sid, "max_edge": 640})
        with Image.open(io.BytesIO(base64.b64decode(small_read["content"][1]["data"]))) as im:
            self.assertLessEqual(max(im.size), 640)

        dsid = self.server.handle_tool_call("sketch_open", {"project": "demo", "context": "skip"})["structuredContent"]["sketch_id"]
        self.assertEqual(self.server.handle_tool_call("_sketch_autosave", {"sketch_id": dsid, "dismissed": True})["structuredContent"]["status"], "dismissed")
        with self.assertRaises(ValueError):
            self.server.handle_tool_call("_sketch_autosave", {"sketch_id": dsid, "vector": vec})
        search_ids = [s["sketch_id"] for s in json.loads(self.server.handle_tool_call("sketch_search", {"project": "demo"})["content"][0]["text"])["sketches"]]
        self.assertNotIn(dsid, search_ids)

    def test_local_window_fallback_security_and_auth(self) -> None:
        sc = self.server.handle_tool_call("sketch_open", {"project": "cli", "context": "arc", "mode": "window"})["structuredContent"]
        sid = sc["sketch_id"]
        wsrv = self.server._get_window_srv()
        conn = http.client.HTTPConnection("127.0.0.1", wsrv.port, timeout=5)
        try:
            conn.request("GET", f"/?sid={sid}", headers={"Host": "evil.example"})
            self.assertEqual(conn.getresponse().status, 403)

            conn.request("GET", "/?sid=%3C/script%3E%3Cscript%3Ealert(1)%3C/script%3E")
            r_xss = conn.getresponse()
            body = r_xss.read().decode("utf-8")
            self.assertEqual(r_xss.status, 200)
            self.assertIn("default-src 'none'", r_xss.getheader("Content-Security-Policy") or "")
            self.assertEqual(r_xss.getheader("X-Content-Type-Options"), "nosniff")
            self.assertNotIn("alert(1)", body)

            conn.request("GET", f"/api/state?sid={sid}")
            self.assertEqual(conn.getresponse().status, 403)

            auth = {"X-Sketchpad-Token": wsrv._token}
            conn.request("GET", "/api/sheet.png?sid=../evil", headers=auth)
            self.assertEqual(conn.getresponse().status, 400)

            conn.request("POST", "/api/autosave", headers={**auth, "Content-Length": "nope"})
            self.assertEqual(conn.getresponse().status, 400)

            payload = json.dumps({"sketch_id": sid, "vector": _make_sample_vector(2, 12)}).encode("utf-8")
            conn.request("POST", "/api/submit", body=payload, headers={**auth, "Content-Type": "application/json"})
            self.assertEqual(conn.getresponse().status, 200)

            conn.request("GET", f"/api/sheet.png?sid={sid}", headers=auth)
            r_png = conn.getresponse()
            self.assertEqual(r_png.status, 200)
            with Image.open(io.BytesIO(r_png.read())) as im:
                self.assertEqual(im.format, "PNG")
        finally:
            conn.close()

    def test_stdio_lifecycle_ndjson_content_length_and_subprocess_eof(self) -> None:
        for use_cl in (False, True):
            resps = _rpc_roundtrip(
                self.server,
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                    {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": sk_schema.APP_URI}},
                    {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "sketch_open", "arguments": {"project": "demo", "context": "slash"}}},
                ],
                content_length=use_cl,
            )
            self.assertEqual([r["id"] for r in resps], [1, 2, 3, 4, 5])
            tools = {t["name"]: t for t in resps[1]["result"]["tools"]}
            self.assertEqual(tools["sketch_open"]["_meta"]["ui"]["resourceUri"], sk_schema.APP_URI)
            self.assertEqual(tools["_sketch_state"]["_meta"]["ui"]["visibility"], ["app"])
            html = resps[3]["result"]["contents"][0]["text"]
            self.assertNotIn("/*__SKETCHPAD_BUNDLE__*/", html)

            sid = resps[4]["result"]["structuredContent"]["sketch_id"]
            vec = _make_sample_vector(4, 12)
            flow = _rpc_roundtrip(
                self.server,
                [
                    {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "_sketch_autosave", "arguments": {"sketch_id": sid, "vector": vec}}},
                    {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "_sketch_submit", "arguments": {"sketch_id": sid, "vector": vec}}},
                    {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "sketch_read", "arguments": {"action": "inbox"}}},
                    {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "sketch_read", "arguments": {"sketch_id": sid}}},
                    {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "sketch_catalog", "arguments": {"sketch_id": sid, "title": "Slash", "summary": "Fast arc", "category": "animation"}}},
                    {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "sketch_search", "arguments": {"query": "Fast arc"}}},
                    {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "sketch_search", "arguments": {"action": "history", "sketch_id": sid}}},
                    b"{broken json",
                ],
                content_length=use_cl,
            )
            self.assertEqual(json.loads(flow[2]["result"]["content"][0]["text"])["items"][0]["sketch_id"], sid)
            self.assertTrue(json.loads(flow[3]["result"]["content"][0]["text"])["needs_catalog"])
            self.assertEqual(json.loads(flow[5]["result"]["content"][0]["text"])["sketches"][0]["sketch_id"], sid)
            self.assertEqual(len(json.loads(flow[6]["result"]["content"][0]["text"])["history"]), 1)
            self.assertEqual(flow[7]["error"]["code"], -32700)

        proc = subprocess.Popen(
            [sys.executable, "-u", str(SKETCHPAD_DIR / "sketchpad_mcp.py"), f"--data-dir={self._tmp.name}/sub"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        out, err = proc.communicate(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8") + b"\n", timeout=10)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(err, b"")
        self.assertEqual(json.loads(out.decode("utf-8").strip())["id"], 1)


if __name__ == "__main__":
    unittest.main()
