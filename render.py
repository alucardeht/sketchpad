"""Deterministic contact-sheet renderer and lean motion-summary extractor for Sketchpad MCP."""

from __future__ import annotations

import functools
import io
import math
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from vector_io import atomic_write_bytes, verify_image_pixels

CHANNEL_PALETTE: dict[str, tuple[int, int, int]] = {
    "base": (30, 36, 43),
    "path": (29, 99, 216),
    "vfx": (217, 59, 43),
    "angle": (27, 138, 90),
}

CHANNEL_LABELS: dict[str, str] = {
    "base": "Base/Pose",
    "path": "Motion/Path",
    "vfx": "VFX/Zone",
    "angle": "Angle/Note",
}

PAPER_BG = (250, 249, 246)
HEADER_BG = (239, 237, 231)
BORDER_COL = (182, 178, 170)
TEXT_COL = (35, 40, 46)
BADGE_BG = (35, 40, 46)
BADGE_FG = (255, 255, 255)


def _grid_dims(n: int) -> tuple[int, int]:
    if n <= 1:
        return 1, 1
    if n == 2:
        return 2, 1
    if n <= 4:
        return 2, 2
    if n <= 6:
        return 3, 2
    return 3, 3


@functools.lru_cache(maxsize=8)
def _load_font(size: int) -> ImageFont.ImageFont:
    candidates = (
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _smooth_polyline(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(pts) < 3:
        return pts
    out: list[tuple[float, float]] = [pts[0]]
    p0 = pts[0]
    for i in range(1, len(pts) - 1):
        p1 = pts[i]
        p2 = ((p1[0] + pts[i + 1][0]) * 0.5, (p1[1] + pts[i + 1][1]) * 0.5)
        span_sq = (p2[0] - p0[0]) ** 2 + (p2[1] - p0[1]) ** 2
        if span_sq < 36.0:
            out.append(p2)
        else:
            steps = (0.33, 0.67, 1.0) if span_sq < 400.0 else (0.25, 0.5, 0.75, 1.0)
            for step in steps:
                u = 1.0 - step
                out.append((
                    u * u * p0[0] + 2.0 * u * step * p1[0] + step * step * p2[0],
                    u * u * p0[1] + 2.0 * u * step * p1[1] + step * step * p2[1],
                ))
        p0 = p2
    out.append(pts[-1])
    return out


def _prepare_ref_underlay(ref_image_path: str, tile_w: int, tile_h: int) -> tuple[Image.Image, tuple[int, int]] | None:
    if not ref_image_path or not Path(ref_image_path).is_file():
        return None
    try:
        with Image.open(ref_image_path) as raw:
            verify_image_pixels(raw)
            ref_fit = raw.convert("RGBA")
        ref_fit.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
        r, g, b, a = ref_fit.split()
        a = a.point(lambda v: int(v * 0.28))
        ref_soft = Image.merge("RGBA", (r, g, b, a))
        return ref_soft, ((tile_w - ref_soft.width) // 2, (tile_h - ref_soft.height) // 2)
    except (OSError, ValueError):
        return None


def _render_single_frame(
    frame: dict[str, Any],
    canvas_w: int,
    canvas_h: int,
    tile_w: int,
    tile_h: int,
    ref_underlay: tuple[Image.Image, tuple[int, int]] | None = None,
) -> Image.Image:
    sx = tile_w / float(max(1, canvas_w))
    sy = tile_h / float(max(1, canvas_h))
    scale = min(sx, sy)

    base = Image.new("RGBA", (tile_w, tile_h), (*PAPER_BG, 255))
    if ref_underlay is not None:
        base.alpha_composite(ref_underlay[0], ref_underlay[1])

    ink = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ink)
    for st in frame.get("strokes") or []:
        pts = st.get("points") or []
        if not pts:
            continue
        erase = bool(st.get("erase", False))
        col = (0, 0, 0, 0) if erase else (*CHANNEL_PALETTE.get(st.get("channel", "base"), CHANNEL_PALETTE["base"]), 255)
        w = max(2, int(round(float(st.get("width") or 3.5) * scale)))
        scaled = _smooth_polyline([(p[0] * sx, p[1] * sy) for p in pts])
        r = w / 2.0
        if len(scaled) == 1:
            x, y = scaled[0]
            draw.ellipse((x - r, y - r, x + r, y + r), fill=col)
        else:
            draw.line(scaled, fill=col, width=w, joint="curve")
            for x, y in (scaled[0], scaled[-1]):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=col)

    base.alpha_composite(ink)
    return base.convert("RGB")


def render_contact_sheet(
    vector: dict[str, Any],
    *,
    ref_image_path: str = "",
    frame_start: int | None = None,
    frame_end: int | None = None,
    context: str = "",
    max_edge: int = 1440,
) -> bytes:
    all_frames = vector.get("frames") or [{"strokes": []}]
    total = len(all_frames)
    lo = max(1, int(frame_start)) if frame_start is not None else 1
    hi = min(total, int(frame_end)) if frame_end is not None else total
    if lo > hi:
        lo, hi = 1, total
    selected = [(idx, all_frames[idx - 1]) for idx in range(lo, hi + 1)]
    cols, rows = _grid_dims(len(selected))

    cw = int(vector.get("canvas_w") or 800)
    ch = int(vector.get("canvas_h") or 500)
    fps = int(vector.get("fps") or 8)

    pad = 12
    header_h = 40
    tile_w = max(260, (max_edge - pad * (cols + 1)) // cols)
    tile_h = max(180, int(round(tile_w * (ch / float(max(1, cw))))))
    sheet_w = cols * tile_w + pad * (cols + 1)
    sheet_h = header_h + rows * tile_h + pad * (rows + 1)
    if sheet_h > max_edge and rows > 1:
        shrink = (max_edge - header_h - pad * (rows + 1)) / float(rows * tile_h)
        tile_w = max(200, int(round(tile_w * shrink)))
        tile_h = max(140, int(round(tile_h * shrink)))
        sheet_w = cols * tile_w + pad * (cols + 1)
        sheet_h = header_h + rows * tile_h + pad * (rows + 1)

    ref_underlay = _prepare_ref_underlay(ref_image_path, tile_w, tile_h)

    sheet = Image.new("RGB", (sheet_w, sheet_h), (225, 222, 214))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((0, 0, sheet_w, header_h), fill=HEADER_BG)
    draw.line((0, header_h - 1, sheet_w, header_h - 1), fill=BORDER_COL, width=1)

    font_hdr = _load_font(14)
    font_badge = _load_font(13)
    range_txt = f"Frames {lo}-{hi}/{total}" if (lo != 1 or hi != total) else f"{total} frame{'s' if total != 1 else ''}"
    hdr_left = f"{range_txt}  |  {fps} FPS"
    if context.strip():
        hdr_left += f"  |  {context.strip()[:56]}"
    used_channels = sorted({st.get("channel", "base") for _, fr in selected for st in (fr.get("strokes") or []) if not st.get("erase")})
    legend_x = sheet_w - pad
    for ch_name in reversed(used_channels):
        label = CHANNEL_LABELS.get(ch_name, ch_name)
        bbox = draw.textbbox((0, 0), label, font=font_badge)
        tw = bbox[2] - bbox[0]
        legend_x -= tw
        draw.text((legend_x - bbox[0], 13 - bbox[1]), label, fill=TEXT_COL, font=font_badge)
        legend_x -= 16
        col = CHANNEL_PALETTE.get(ch_name, CHANNEL_PALETTE["base"])
        draw.ellipse((legend_x, 14, legend_x + 11, 25), fill=col)
        legend_x -= 14

    hdr_max_w = max(140, legend_x - pad - 12)
    while len(hdr_left) > 12:
        hbb = draw.textbbox((0, 0), hdr_left, font=font_hdr)
        if (hbb[2] - hbb[0]) <= hdr_max_w:
            break
        hdr_left = hdr_left[:-4].rstrip() + "..."
    hbb = draw.textbbox((0, 0), hdr_left, font=font_hdr)
    draw.text((pad - hbb[0], 12 - hbb[1]), hdr_left, fill=TEXT_COL, font=font_hdr)

    for idx_in_grid, (frame_num, frame_data) in enumerate(selected):
        r, c = idx_in_grid // cols, idx_in_grid % cols
        x0 = pad + c * (tile_w + pad)
        y0 = header_h + pad + r * (tile_h + pad)
        tile = _render_single_frame(frame_data, cw, ch, tile_w, tile_h, ref_underlay=ref_underlay)
        sheet.paste(tile, (x0, y0))
        draw.rectangle((x0, y0, x0 + tile_w - 1, y0 + tile_h - 1), outline=BORDER_COL, width=2)
        badge_txt = f"#{frame_num:02d}"
        bb = draw.textbbox((0, 0), badge_txt, font=font_badge)
        bw, bh = (bb[2] - bb[0]) + 14, (bb[3] - bb[1]) + 8
        draw.rectangle((x0 + 6, y0 + 6, x0 + 6 + bw, y0 + 6 + bh), fill=BADGE_BG)
        draw.text((x0 + 13 - bb[0], y0 + 10 - bb[1]), badge_txt, fill=BADGE_FG, font=font_badge)

    out = io.BytesIO()
    sheet.save(out, format="PNG", optimize=True)
    return out.getvalue()


def save_contact_sheet_atomic(path: Path, png_bytes: bytes) -> None:
    atomic_write_bytes(path, png_bytes)


def summarize_vectors(vector: dict[str, Any]) -> dict[str, Any]:
    cw = float(max(1, int(vector.get("canvas_w") or 800)))
    ch = float(max(1, int(vector.get("canvas_h") or 500)))
    frames_out: list[dict[str, Any]] = []
    channels_all: set[str] = set()
    for idx, fr in enumerate(vector.get("frames") or [], 1):
        per_ch: dict[str, dict[str, Any]] = {}
        for st in fr.get("strokes") or []:
            if st.get("erase"):
                continue
            pts = st.get("points") or []
            if not pts:
                continue
            cname = str(st.get("channel") or "base")
            channels_all.add(cname)
            entry = per_ch.setdefault(cname, {"strokes": 0, "xs": [], "ys": [], "dx": 0.0, "dy": 0.0})
            entry["strokes"] += 1
            for p in pts:
                entry["xs"].append(p[0] / cw)
                entry["ys"].append(p[1] / ch)
            entry["dx"] += (pts[-1][0] - pts[0][0]) / cw
            entry["dy"] += (pts[-1][1] - pts[0][1]) / ch
        ch_summary: dict[str, Any] = {}
        for cname, info in sorted(per_ch.items()):
            dx, dy = round(info["dx"], 3), round(info["dy"], 3)
            mag = math.hypot(dx, dy)
            ch_summary[cname] = {
                "strokes": info["strokes"],
                "bbox": [round(min(info["xs"]), 2), round(min(info["ys"]), 2), round(max(info["xs"]), 2), round(max(info["ys"]), 2)],
                "net_vec": [dx, dy],
                "angle_deg": round(math.degrees(math.atan2(-dy, dx)), 1) if mag >= 0.02 else None,
            }
        frames_out.append({"frame": idx, "channels": ch_summary})
    return {"frame_count": len(frames_out), "fps": int(vector.get("fps") or 8), "channels_used": sorted(channels_all), "frames": frames_out}
