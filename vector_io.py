"""Shared vector sanitization, atomic IO, and reference encoding helpers for Sketchpad MCP."""

from __future__ import annotations

import base64
import datetime as _dt
import io
import math
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Any

from PIL import Image

MAX_FRAMES_PER_SHEET = 9
MAX_REF_BYTES = 25 * 1024 * 1024
MAX_REF_PIXELS = 40_000_000
MAX_INLINE_REF_BYTES = 350 * 1024
ALLOWED_CATEGORIES = ("animation", "vfx", "pose", "camera", "layout", "other")
ALLOWED_REF_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ALLOWED_CHANNELS = {"base", "path", "vfx", "angle"}
SKETCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")

DEFAULT_CANVAS_W = 800
DEFAULT_CANVAS_H = 500


def default_data_dir() -> Path:
    env_dir = os.environ.get("SKETCHPAD_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "sketchpad-mcp"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "sketchpad-mcp"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "sketchpad-mcp"


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_sketch_id() -> str:
    return f"sk_{_dt.datetime.now().strftime('%Y%m%d')}_{secrets.token_hex(3)}"


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    if sys.platform == "win32":
        is_junc = getattr(os.path, "isjunction", None)
        if callable(is_junc) and is_junc(str(path)):
            return True
    return False


def validate_sketch_id(sketch_id: str) -> str:
    sid = str(sketch_id or "").strip()
    if not SKETCH_ID_RE.match(sid):
        raise ValueError("Invalid sketch_id format")
    return sid


def safe_int(val: Any, default: int, lo: int, hi: int) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def safe_float(val: Any, default: float, lo: float, hi: float) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(lo, min(hi, num))


def verify_image_pixels(im: Image.Image) -> None:
    w, h = im.size
    if w <= 0 or h <= 0 or (w * h) > MAX_REF_PIXELS:
        raise ValueError(f"Reference image dimensions exceed {MAX_REF_PIXELS} pixel limit")


def default_vector(fps: int = 8) -> dict[str, Any]:
    return {
        "canvas_w": DEFAULT_CANVAS_W,
        "canvas_h": DEFAULT_CANVAS_H,
        "fps": safe_int(fps, 8, 1, 30),
        "frames": [{"strokes": []}],
    }


def sanitize_vector(vector: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(vector, dict):
        return default_vector()
    cw = safe_int(vector.get("canvas_w"), DEFAULT_CANVAS_W, 200, 2400)
    ch = safe_int(vector.get("canvas_h"), DEFAULT_CANVAS_H, 150, 1800)
    fps = safe_int(vector.get("fps"), 8, 1, 30)
    raw_frames = vector.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raw_frames = [{"strokes": []}]
    frames: list[dict[str, Any]] = []
    for fr in raw_frames[:MAX_FRAMES_PER_SHEET]:
        raw_strokes = fr.get("strokes") if isinstance(fr, dict) else []
        strokes: list[dict[str, Any]] = []
        if isinstance(raw_strokes, list):
            for st in raw_strokes[:500]:
                if not isinstance(st, dict):
                    continue
                ch_name = str(st.get("channel") or "base").strip().lower()
                if ch_name not in ALLOWED_CHANNELS:
                    ch_name = "base"
                raw_pts = st.get("points")
                if not isinstance(raw_pts, list) or not raw_pts:
                    continue
                pts: list[list[float]] = []
                for pt in raw_pts[:4000]:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        if isinstance(pt[0], bool) or isinstance(pt[1], bool):
                            continue
                        try:
                            x, y = float(pt[0]), float(pt[1])
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(x) and math.isfinite(y):
                            pts.append([round(max(0.0, min(float(cw), x)), 2), round(max(0.0, min(float(ch), y)), 2)])
                if pts:
                    strokes.append({
                        "channel": ch_name,
                        "erase": bool(st.get("erase", False)),
                        "width": safe_float(st.get("width"), 3.5, 1.0, 48.0),
                        "points": pts,
                    })
        frames.append({"strokes": strokes})
    return {"canvas_w": cw, "canvas_h": ch, "fps": fps, "frames": frames}


def has_drawable_content(vector: dict[str, Any], ref_path: str = "") -> bool:
    if ref_path and Path(ref_path).is_file():
        return True
    for fr in vector.get("frames") or []:
        for st in fr.get("strokes") or []:
            if not st.get("erase") and st.get("points"):
                return True
    return False


def decode_data_url(data_url: str) -> bytes:
    if not data_url.startswith("data:image/") or ";base64," not in data_url:
        raise ValueError("Invalid image data URL")
    return base64.b64decode(data_url.split(";base64,", 1)[1], validate=True)


def encode_ref_preview_data_url(path_str: str, max_edge: int = 960) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.is_file():
        return ""
    try:
        with Image.open(p) as im:
            verify_image_pixels(im)
            im = im.convert("RGBA")
            if max(im.size) > max_edge:
                im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="PNG", optimize=True)
            raw = buf.getvalue()
            if len(raw) <= MAX_INLINE_REF_BYTES:
                return f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}"
            bg = Image.new("RGB", im.size, (250, 249, 246))
            bg.paste(im, mask=im.split()[3])
            jbuf = io.BytesIO()
            bg.save(jbuf, format="JPEG", quality=80, optimize=True)
            jraw = jbuf.getvalue()
            if len(jraw) <= MAX_INLINE_REF_BYTES:
                return f"data:image/jpeg;base64,{base64.b64encode(jraw).decode('ascii')}"
    except (OSError, ValueError):
        return ""
    return ""
