"""Lightweight localhost-only window fallback for CLI MCP hosts without MCP App UI."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from vector_io import validate_sketch_id

MAX_BODY_BYTES = 16 * 1024 * 1024
STANDALONE_CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'self'"


def _safe_boot_json(payload: dict[str, Any]) -> str:
    return (
        json.dumps(payload, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _launch_app_window(url: str) -> None:
    if sys.platform == "win32":
        candidates = [
            shutil.which("msedge"),
            shutil.which("chrome"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ]
        for exe in candidates:
            if exe and os.path.isfile(exe):
                subprocess.Popen([exe, f"--app={url}", "--window-size=760,590"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    elif sys.platform == "darwin":
        for app_path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if os.path.isfile(app_path):
                subprocess.Popen([app_path, f"--app={url}", "--window-size=760,590"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    else:
        for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(exe)
            if found:
                subprocess.Popen([found, f"--app={url}", "--window-size=760,590"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    webbrowser.open(url)


class LocalWindowServer:
    def __init__(self, mcp_server: Any) -> None:
        self._mcp = mcp_server
        self._token = secrets.token_urlsafe(24)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.port = 0

    def ensure_started(self) -> int:
        with self._lock:
            if self._httpd is not None:
                return self.port
            owner = self

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, fmt: str, *args: Any) -> None:
                    return

                def _host_ok(self) -> bool:
                    host = (self.headers.get("Host") or "").strip().lower()
                    return host in (f"127.0.0.1:{owner.port}", f"localhost:{owner.port}")

                def _auth_ok(self) -> bool:
                    got = self.headers.get("X-Sketchpad-Token", "")
                    return bool(got) and hmac.compare_digest(got, owner._token)

                def _send_security_headers(self, csp: str = "") -> None:
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Referrer-Policy", "no-referrer")
                    if csp:
                        self.send_header("Content-Security-Policy", csp)

                def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                    raw = json.dumps(payload, ensure_ascii=True).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self._send_security_headers()
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

                def do_GET(self) -> None:
                    if not self._host_ok():
                        self._send_json(403, {"error": "invalid host"})
                        return
                    parsed = urllib.parse.urlparse(self.path)
                    qs = urllib.parse.parse_qs(parsed.query)
                    if parsed.path == "/":
                        raw_sid = (qs.get("sid") or [""])[0]
                        try:
                            sid = validate_sketch_id(raw_sid) if raw_sid else ""
                        except ValueError:
                            sid = ""
                        html = owner._mcp.read_app_html()
                        boot = f"<script>window.__SKETCHPAD_STANDALONE__={_safe_boot_json({'sketch_id': sid})};</script>"
                        page = html.replace("</head>", boot + "</head>", 1).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self._send_security_headers(STANDALONE_CSP)
                        self.send_header("Content-Length", str(len(page)))
                        self.end_headers()
                        self.wfile.write(page)
                        return
                    if not self._auth_ok():
                        self._send_json(403, {"error": "forbidden"})
                        return
                    if parsed.path == "/api/state":
                        sid = (qs.get("sid") or [""])[0]
                        try:
                            res = owner._mcp.handle_tool_call("_sketch_state", {"sketch_id": sid})
                            self._send_json(200, res.get("structuredContent") or {})
                        except Exception as exc:
                            self._send_json(400, {"error": str(exc)})
                        return
                    if parsed.path == "/api/sheet.png":
                        sid = (qs.get("sid") or [""])[0]
                        try:
                            data = owner._mcp.read_sheet_png_bytes(sid)
                        except ValueError as exc:
                            self._send_json(400, {"error": str(exc)})
                            return
                        if data is None:
                            self._send_json(404, {"error": "sheet not found"})
                            return
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self._send_security_headers()
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    self._send_json(404, {"error": "not found"})

                def do_POST(self) -> None:
                    if not self._host_ok() or not self._auth_ok():
                        self._send_json(403, {"error": "forbidden"})
                        return
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        self._send_json(400, {"error": "invalid content-length"})
                        return
                    if length <= 0 or length > MAX_BODY_BYTES:
                        self._send_json(413, {"error": "invalid body size"})
                        return
                    try:
                        body = json.loads(self.rfile.read(length).decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        self._send_json(400, {"error": "invalid json"})
                        return
                    tool = {"/api/autosave": "_sketch_autosave", "/api/submit": "_sketch_submit"}.get(self.path)
                    if not tool:
                        self._send_json(404, {"error": "not found"})
                        return
                    try:
                        res = owner._mcp.handle_tool_call(tool, body if isinstance(body, dict) else {})
                        self._send_json(200, res.get("structuredContent") or {"ok": True})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            httpd.daemon_threads = True
            self._httpd = httpd
            self.port = int(httpd.server_address[1])
            self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            self._thread.start()
            return self.port

    def url_for(self, sketch_id: str) -> str:
        port = self.ensure_started()
        return f"http://127.0.0.1:{port}/?sid={urllib.parse.quote(sketch_id)}#t={urllib.parse.quote(self._token)}"

    def open_window(self, sketch_id: str, launch_browser: bool = True) -> str:
        url = self.url_for(sketch_id)
        if launch_browser:
            _launch_app_window(url)
        return url

    def close(self) -> None:
        with self._lock:
            if self._httpd is not None:
                try:
                    self._httpd.shutdown()
                    self._httpd.server_close()
                except OSError:
                    pass
                self._httpd = None
                self._thread = None
