#!/usr/bin/env python3
"""Local-first cross-platform Sketchpad stdio MCP server with MCP App inline canvas."""

from __future__ import annotations

import base64
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import fallback_http as sk_http  # noqa: E402
import render as sk_render  # noqa: E402
import schema as sk_schema  # noqa: E402
import store as sk_store  # noqa: E402
import vector_io as sk_io  # noqa: E402


def _resolve_app_html() -> Path:
    override = os.environ.get("SKETCHPAD_APP_HTML", "").strip()
    return Path(override) if override else (HERE / "ui" / "app.html")


class SketchpadMcpServer:
    def __init__(self, data_dir: Path | None = None, *, auto_launch_window: bool = True) -> None:
        self.store = sk_store.SketchStore(data_dir=data_dir)
        self.auto_launch_window = auto_launch_window
        self._lock = threading.Lock()
        self._window_srv: sk_http.LocalWindowServer | None = None
        self._html_cache: tuple[Path, int, int, str] | None = None

    def close(self) -> None:
        if self._window_srv is not None:
            self._window_srv.close()
            self._window_srv = None

    def _get_window_srv(self) -> sk_http.LocalWindowServer:
        if self._window_srv is None:
            self._window_srv = sk_http.LocalWindowServer(self)
        return self._window_srv

    def read_app_html(self) -> str:
        html_path = _resolve_app_html()
        if not html_path.is_file():
            raise FileNotFoundError(f"Sketchpad UI bundle missing: {html_path}")
        st = html_path.stat()
        cached = self._html_cache
        if cached and cached[0] == html_path and cached[1] == st.st_mtime_ns and cached[2] == st.st_size:
            return cached[3]
        text = html_path.read_text(encoding="utf-8")
        self._html_cache = (html_path, st.st_mtime_ns, st.st_size, text)
        return text

    def read_sheet_png_bytes(self, sketch_id: str) -> bytes | None:
        sid = sk_io.validate_sketch_id(sketch_id)
        with self._lock:
            rec = self.store.get_sketch(sid)
            if not rec or not rec.get("sheet_path"):
                return None
            sp = Path(rec["sheet_path"]).resolve()
            if not sp.is_relative_to(self.store.sketches_dir.resolve()) or not sp.is_file():
                return None
            return sp.read_bytes()

    def handle_tool_call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        dispatch = {
            "sketch_open": self._tool_open, "_sketch_state": self._tool_state,
            "_sketch_autosave": self._tool_autosave, "_sketch_submit": self._tool_submit,
            "sketch_read": self._tool_read, "sketch_catalog": self._tool_catalog, "sketch_search": self._tool_search,
        }
        fn = dispatch.get(name)
        if fn is None:
            raise ValueError(f"Unknown tool: {name}")
        with self._lock:
            return fn(args)

    def _state_payload(self, rec: dict[str, Any], vec: dict[str, Any]) -> dict[str, Any]:
        return {
            "sketch_id": rec["id"], "version": rec["version"], "status": rec["status"],
            "project": rec["project"], "context": rec["context"], "title": rec["title"],
            "frame_count": rec["frame_count"], "fps": rec["fps"],
            "max_frames": sk_io.MAX_FRAMES_PER_SHEET, "vector": vec,
            "ref_data_url": sk_io.encode_ref_preview_data_url(rec.get("ref_path", "")),
        }

    def _tool_open(self, args: dict[str, Any]) -> dict[str, Any]:
        rec, vec = self.store.create_or_reopen(
            sketch_id=args.get("sketch_id"), project=str(args.get("project") or ""),
            context=str(args.get("context") or ""), reference_image_path=args.get("reference_image_path"),
            fps=sk_io.safe_int(args.get("fps"), 8, 1, 30),
        )
        structured = self._state_payload(rec, vec)
        mode = str(args.get("mode") or os.environ.get("SKETCHPAD_MODE") or "inline").strip().lower()
        if mode == "window":
            url = self._get_window_srv().open_window(rec["id"], launch_browser=self.auto_launch_window)
            structured["window_url"] = url.split("#", 1)[0]
            where = "in local window"
        else:
            where = "inline"
        msg = f"Sketchpad opened {where} (sketch_id={rec['id']}, v{rec['version']}). Waiting for user to draw and press Send."
        return {"content": [{"type": "text", "text": msg}], "structuredContent": structured}

    def _tool_state(self, args: dict[str, Any]) -> dict[str, Any]:
        sid = str(args["sketch_id"])
        rec = self.store.get_sketch(sid)
        if not rec:
            raise ValueError(f"Sketch not found: {sid}")
        return {"content": [{"type": "text", "text": rec["status"]}], "structuredContent": self._state_payload(rec, self.store.load_vector(sid))}

    def _tool_autosave(self, args: dict[str, Any]) -> dict[str, Any]:
        sid = str(args["sketch_id"])
        if args.get("clear_ref"):
            self.store.clear_reference(sid)
        if args.get("ref_data_url"):
            self.store.ingest_reference_bytes(sid, sk_io.decode_data_url(str(args["ref_data_url"])))
        dismissed = bool(args.get("dismissed", False))
        vec = args["vector"] if isinstance(args.get("vector"), dict) else (self.store.load_vector(sid) if dismissed else None)
        rec = self.store.save_vector(sid, vec, dismissed=dismissed) if vec is not None else self.store.get_sketch(sid)
        return {"content": [{"type": "text", "text": "dismissed" if dismissed else "saved"}], "structuredContent": {"ok": True, "sketch_id": sid, "status": rec["status"] if rec else "draft", "frame_count": rec["frame_count"] if rec else 0}}

    def _tool_submit(self, args: dict[str, Any]) -> dict[str, Any]:
        sid = str(args["sketch_id"])
        rec = self.store.get_sketch(sid)
        if not rec:
            raise ValueError(f"Sketch not found: {sid}")
        if rec["status"] in sk_store.FINALIZED_STATUSES:
            raise ValueError(f"Sketch is already {rec['status']}")
        vec = sk_io.sanitize_vector(args["vector"])
        if not sk_io.has_drawable_content(vec, rec.get("ref_path", "")):
            raise ValueError("Cannot submit an empty sketch; draw at least one stroke or attach a reference image")
        png_bytes = sk_render.render_contact_sheet(vec, ref_image_path=rec.get("ref_path", ""), context=rec.get("context", ""))
        sheet_path = self.store.sketches_dir / sid / f"v{rec['version']}_sheet.png"
        sk_render.save_contact_sheet_atomic(sheet_path, png_bytes)
        updated = self.store.save_vector(sid, vec, submitted=True, sheet_path=str(sheet_path))
        return {"content": [{"type": "text", "text": f"submitted {sid}"}], "structuredContent": {"ok": True, "sketch_id": updated["id"], "frame_count": updated["frame_count"], "fps": updated["fps"], "channels_used": updated["channels_used"]}}

    def _tool_read(self, args: dict[str, Any]) -> dict[str, Any]:
        if str(args.get("action") or "read").lower() == "inbox":
            items = self.store.list_inbox(limit=20)
            slim = [{"sketch_id": i["id"], **{k: i[k] for k in ("version", "project", "context", "frame_count", "fps", "updated_at")}} for i in items]
            return {"content": [{"type": "text", "text": json.dumps({"inbox_count": len(slim), "items": slim}, indent=2)}]}
        sid = args.get("sketch_id")
        rec = self.store.get_sketch(sid) if sid else self.store.latest_submitted()
        if not rec:
            return {"content": [{"type": "text", "text": "No submitted sketches found yet."}], "isError": True}
        vec = self.store.load_vector(rec["id"])
        f_start, f_end = args.get("frame_start"), args.get("frame_end")
        max_edge = sk_io.safe_int(args.get("max_edge"), 1440, 512, 1920)
        if f_start is None and f_end is None and max_edge == 1440 and rec.get("sheet_path") and Path(rec["sheet_path"]).is_file():
            png_bytes = Path(rec["sheet_path"]).read_bytes()
        else:
            png_bytes = sk_render.render_contact_sheet(vec, ref_image_path=rec.get("ref_path", ""), frame_start=f_start, frame_end=f_end, context=rec.get("context", ""), max_edge=max_edge)
        meta = {
            "sketch_id": rec["id"], "version": rec["version"], "parent_id": rec["parent_id"],
            "title": rec["title"], "project": rec["project"], "category": rec["category"],
            "tags": rec["tags"], "context": rec["context"], "catalog_status": rec["catalog_status"],
            "needs_catalog": rec["catalog_status"] != "cataloged", "sheet_path": rec["sheet_path"],
            "motion_summary": sk_render.summarize_vectors(vec),
        }
        return {"content": [{"type": "text", "text": json.dumps(meta, indent=2)}, {"type": "image", "data": base64.b64encode(png_bytes).decode("ascii"), "mimeType": "image/png"}]}

    def _tool_catalog(self, args: dict[str, Any]) -> dict[str, Any]:
        updated = self.store.catalog_sketch(
            str(args["sketch_id"]), title=str(args["title"]), project=str(args.get("project") or ""),
            category=str(args.get("category") or "other"), tags=args.get("tags"),
            summary=str(args.get("summary") or ""), frame_summaries=args.get("frame_summaries"),
        )
        return {"content": [{"type": "text", "text": json.dumps({"ok": True, "sketch": updated}, indent=2)}]}

    def _tool_search(self, args: dict[str, Any]) -> dict[str, Any]:
        if str(args.get("action") or "search").lower() == "history":
            return {"content": [{"type": "text", "text": json.dumps({"history": self.store.get_history(str(args["sketch_id"]))}, indent=2)}]}
        rows = self.store.search_sketches(
            query=str(args.get("query") or ""), project=str(args.get("project") or ""),
            category=str(args.get("category") or ""), include_uncataloged=bool(args.get("include_uncataloged", True)),
            limit=sk_io.safe_int(args.get("limit"), 15, 1, 50),
        )
        slim = [{"sketch_id": r["id"], **{k: r[k] for k in ("version", "title", "project", "category", "tags", "summary", "frame_count", "fps", "catalog_status", "updated_at")}} for r in rows]
        return {"content": [{"type": "text", "text": json.dumps({"count": len(slim), "sketches": slim}, indent=2)}]}


def _write_rpc(writer: Any, payload: dict[str, Any], content_length: bool) -> None:
    body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    writer.write((f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body) if content_length else (body + b"\n"))
    writer.flush()


def handle_rpc(server: SketchpadMcpServer, msg: dict[str, Any]) -> dict[str, Any] | None:
    req_id, method = msg.get("id"), str(msg.get("method") or "")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if req_id is None:
        return None
    try:
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": str(params.get("protocolVersion") or "2024-11-05"), "capabilities": {"tools": {}, "resources": {}}, "serverInfo": {"name": sk_schema.SERVER_NAME, "version": sk_schema.SERVER_VERSION}}}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": sk_schema.ALL_TOOLS_SCHEMA}}
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": [{"uri": sk_schema.APP_URI, "name": "Sketchpad", "description": "Minimal inline flipbook drawing canvas", "mimeType": sk_schema.APP_MIME, "_meta": {"ui": {"prefersBorder": False}}}]}}
        if method == "resources/read":
            if str(params.get("uri") or "") != sk_schema.APP_URI:
                raise ValueError(f"Unknown resource URI: {params.get('uri')}")
            return {"jsonrpc": "2.0", "id": req_id, "result": {"contents": [{"uri": sk_schema.APP_URI, "mimeType": sk_schema.APP_MIME, "text": server.read_app_html(), "_meta": {"ui": {"prefersBorder": False}}}]}}
        if method == "tools/call":
            tname, targs = str(params.get("name") or ""), (params.get("arguments") if isinstance(params.get("arguments"), dict) else {})
            try:
                res = server.handle_tool_call(tname, targs)
            except Exception as tool_exc:
                res = {"content": [{"type": "text", "text": str(tool_exc)}], "isError": True}
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}


def serve_stdio(server: SketchpadMcpServer, in_stream: Any = None, out_stream: Any = None) -> None:
    reader = in_stream if in_stream is not None else sys.stdin.buffer
    writer = out_stream if out_stream is not None else sys.stdout.buffer
    while True:
        first = reader.readline()
        if not first:
            break
        stripped = first.strip()
        if not stripped:
            continue
        content_length = not stripped.startswith((b"{", b"["))
        if content_length:
            length, hdr = 0, stripped
            while True:
                if hdr.lower().startswith(b"content-length:"):
                    try:
                        length = int(hdr.split(b":", 1)[1].strip())
                    except ValueError:
                        length = 0
                nxt = reader.readline()
                if not nxt or nxt in (b"\r\n", b"\n"):
                    break
                hdr = nxt.strip()
            if length <= 0:
                continue
            raw = reader.read(length)
            if len(raw) < length:
                break
        else:
            raw = stripped
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            _write_rpc(writer, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}, content_length)
            continue
        resp = handle_rpc(server, msg)
        if resp is not None:
            _write_rpc(writer, resp, content_length)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    data_dir = next((Path(a.split("=", 1)[1]) for a in args if a.startswith("--data-dir=")), None)
    if "--version" in args:
        print(f"{sk_schema.SERVER_NAME} {sk_schema.SERVER_VERSION} (python)")
        return 0
    srv = SketchpadMcpServer(data_dir=data_dir)
    if "--self-check" in args:
        hp = _resolve_app_html()
        print(json.dumps({"server": sk_schema.SERVER_NAME, "version": sk_schema.SERVER_VERSION, "data_dir": str(srv.store.root), "app_html_exists": hp.is_file(), "app_html_bytes": hp.stat().st_size if hp.is_file() else 0}, indent=2))
        return 0
    if "--open" in args:
        rec, _ = srv.store.create_or_reopen()
        url = srv._get_window_srv().open_window(rec["id"], launch_browser=True)
        print(f"Sketchpad standalone opened: {url.split('#', 1)[0]} (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            srv.close()
        return 0
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        serve_stdio(srv)
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
