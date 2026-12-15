---
name: sketchpad
description: Open, read, visually interpret, auto-catalog, search, and reopen pen-tablet flipbook sketches via the local sketchpad MCP App whenever the user asks to draw/sketch or when motion, trajectory, angle, pose, camera, or VFX intent is easier to show than describe in text. Not for final AI art generation or full UI design tools.
---

# Sketchpad

Use the local `sketchpad` MCP server (`sketch_open`, `sketch_read`, `sketch_catalog`, `sketch_search`) as a zero-friction visual communication channel for quick pen-tablet sketches of motion arcs, angles, timing, poses, camera framing, or VFX zones.

## 1. When to Open (`sketch_open`)

- **Trigger immediately** when the user asks to open the board/sketchpad or draw an idea, OR proactively offer/open it when a motion path, attack arc, recoil, angle, camera path, or VFX silhouette is ambiguous in text.
- **Pre-fill context:** Pass the active workspace name as `project`, a short `context` label (3–6 words), and `reference_image_path` whenever a relevant screenshot, viewport frame, or concept image already exists on disk.
- **Non-blocking turn:** After `sketch_open` succeeds, reply in 1–2 short lines inviting the user to draw and click `Send`, then stop calling tools and wait.
- **Host mode:** Leave `mode="inline"` (default) on SEP-1865 MCP App hosts (Antigravity, Claude Desktop, VS Code). Only pass `mode="window"` when operating inside a CLI-only MCP client that cannot render `ui://` apps.

## 2. Read and Visually Inspect (`sketch_read`)

- Whenever the user submits a sketch (or says they drew in a standalone window -> `sketch_read(action="inbox")` or `sketch_read()` with no ID for the latest submission), call `sketch_read`.
- **Mandatory image inspection:** Never interpret a sketch from `motion_summary` JSON alone. If the MCP host offloads the returned `image/png` block to a file path, immediately inspect that PNG (or `sheet_path`) with your file/image viewer before answering or cataloging.
- **Zoomed slices on dense sequences:** When a 6–9 frame sheet contains small annotations, overlapping arcs, or fine timing beats that are not crisp at overview scale, call `sketch_read` again with `frame_start` and `frame_end` (e.g., 2–3 frames per slice) and inspect the zoomed PNG.
- **Color channels:** Read the legend in the sheet header (`Base/Pose` charcoal, `Motion/Path` blue, `VFX/Zone` red, `Angle/Note` green) together with frame numbers `#01..#09` (left-to-right, top-to-bottom) and the header FPS.

## 3. Mandatory Automatic Cataloging (`sketch_catalog`)

- Check `needs_catalog` in `sketch_read`'s JSON metadata. Whenever `needs_catalog` is `true`, **immediately call `sketch_catalog` in the same turn** without asking the user to name or organize the sketch.
- Populate:
  - `title`: short descriptive English title (3–7 words) naming the motion, pose, angle, or effect.
  - `project`: current project or workspace name.
  - `category`: one of `animation`, `vfx`, `pose`, `camera`, `layout`, `other`.
  - `tags`: 3–6 concise lowercase search terms (motion shape, subject, mechanic).
  - `summary`: objective 1–2 sentence description of trajectory, direction, timing (FPS), and zones.
  - `frame_summaries`: concise per-frame beat list (`#01..#N`).

## 4. Align Before Mutating Code or Assets

- After cataloging, state what you understood in 2–5 short lines (frame-by-frame motion, angles, timing at the sketched FPS, and VFX zones) and confirm with the user before changing code, rigs, shaders, or assets—unless the user already explicitly instructed you to implement immediately after sending the sketch.
- Keep the explanation grounded strictly in what is visible on the contact sheet; flag any ambiguous direction, depth axis, or timing beat directly instead of guessing.

## 5. Continuity and Versioned Iteration (`sketch_search`)

- Whenever the user references an earlier sketch ("reopen that slash sketch so I can change the ending"), search first with `sketch_search(query=..., project=...)` instead of creating an unlinked blank sheet.
- Reopen the matching `sketch_id` via `sketch_open(sketch_id=...)` so the user edits the original strokes and saves a linked version (`v2`, `v3`, ...) traceable via `sketch_search(action="history", sketch_id=...)`.
