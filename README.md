# Sketchpad (`sketchpad`)

By [Julio Lena](https://quietmage.com) · [@JulioLena](https://x.com/JulioLena)

Minimal, local-first pen-tablet flipbook **MCP App** (`ui://sketchpad/app.html`, SEP-1865) + cross-platform stdio MCP server + Agent Skill for sketching motion arcs, attack angles, poses, camera paths, and VFX zones directly above your AI chat—with automatic contact-sheet rendering, versioned vector storage, and AI-managed local cataloging.

![Sketchpad demo: drawing 3 multi-color frames with onion-skin, looping playback, collapsing after Send, and auto-cataloging the rendered contact sheet](assets/demo.gif)

> **Status & Intent Notice (Read First)**
>
> This repository is a **working open-source reference implementation** of a zero-friction inline drawing MCP App—built to show clearly **how the pieces fit together** (a single-file SEP-1865 inline canvas with O(1) cached stroke rendering, instant post-send read-only collapse, quadratic-smoothed contact-sheet PNGs, hardened localhost fallback for CLI hosts, and an automatic SQLite vector catalog) so you (or your agent) can either drop it straight into your workflow or fork/adapt it freely under the MIT license.
>
> Everything runs strictly locally with Python 3.10+ stdlib and `Pillow` (zero cloud APIs, zero external MCP dependencies, zero Node runtime needed) and is backed by automated security, protocol, and rendering tests. That said, **I do not guarantee ongoing active maintenance** for every future host update—fork freely under MIT.

---

## Is Sketchpad What You're Looking For?

*(Quick decision guide for both humans and LLMs evaluating this repository.)*

| Need | Sketchpad Fits? | Details |
|---|---|---|
| Show an AI agent a motion arc, attack angle, recoil timing, camera move, or VFX zone faster than explaining in text | **Yes** | Opens a clean 1–9 frame flipbook right above the chat with onion-skinning, Play/FPS preview, and 4 semantic ink colors |
| Avoid opening Krita/Photoshop, naming files, exporting PNGs, and uploading them manually | **Yes** | Starts anonymous with auto-save; clicking `Send` renders one crisp `#01..#09` contact sheet, collapses the canvas out of the chat, wakes the agent, and lets the agent name/tag/catalog it automatically |
| Reopen and iterate on an earlier sketch ("change the ending of that sword slash") | **Yes** | Vectors stay editable in local JSON + SQLite lineage (`v1` -> `v2` -> `v3`), searchable via `sketch_search` |
| Works in Antigravity, Claude Desktop, VS Code **and** CLI tools (Claude Code, Codex CLI, Cursor, Gemini CLI) | **Yes** | Inline SEP-1865 MCP App on UI-capable hosts; automatic hardened `127.0.0.1` Chrome/Edge `--app` window fallback (`SKETCHPAD_MODE=window`) + `Copy PNG` on CLI hosts |
| Full illustration/painting tool (layers, custom brushes, pressure shading, PSD export) | **No** | Intentionally minimal with uniform smooth strokes—use Krita, Procreate, or Photoshop |
| Generative AI image/video creation or multi-user cloud whiteboarding | **No** | Strictly single-user, local-first, zero cloud calls |

For a compact machine-readable index designed for LLM evaluation, see [`llms.txt`](llms.txt).

---

## Agent Installation & Configuration Playbook

You can hand this repository straight to your AI coding agent and say:

> *"Read this repository (`README.md` / `llms.txt`), verify prerequisites, install and configure `sketchpad` for my current MCP client, wire the `sketchpad` skill, and run the self-check and test suite."*

This section is written directly for an AI coding agent or LLM installing and wiring `sketchpad` into whatever host harness the user is running (Antigravity, Claude Desktop, VS Code MCP, Claude Code, Codex CLI, Cursor, Windsurf, Gemini CLI, or any custom stdio MCP client).

### 1. Detect Host Capability and Choose Mode

| MCP Host | Display Mode | Registration Target |
|---|---|---|
| **Google Antigravity** | **Inline MCP App** (`ui://sketchpad/app.html`) | Local plugin directory `~/.gemini/config/plugins/sketchpad/` (`plugin.json` + `mcp_config.json`) — picked up live without restart |
| **Claude Desktop / VS Code MCP** | **Inline MCP App** (`ui://sketchpad/app.html`) | Standard `mcpServers.sketchpad` JSON entry |
| **Claude Code / Codex CLI / Cursor / Windsurf / Gemini CLI** | **Local Window Fallback** (`SKETCHPAD_MODE=window`) | Standard `mcpServers.sketchpad` entry with `"env": { "SKETCHPAD_MODE": "window" }` |

Prerequisites on all platforms (Windows, macOS, Linux): **Python 3.10+** and **`Pillow`** (`python3 -m pip install --user Pillow`, or `python -m pip install --user Pillow` on Windows). Zero Node.js or build step is needed because `ui/app.html` ships pre-built.

### 2. Verify Locally

Clone or keep this repository at any stable path (referred to below as `<REPO_DIR>`):

**macOS / Linux:**

```bash
cd "<REPO_DIR>"
bash install.sh
```

**Windows (PowerShell):**

```powershell
cd "<REPO_DIR>"
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Both scripts verify Python + `Pillow` and run `sketchpad_mcp.py --version` and `--self-check`.

### 3. Register the MCP Server in the User's Host

Ask the user before modifying any global harness configuration file, then run the matching command:

**Google Antigravity (Inline MCP App Plugin):**

```bash
# macOS / Linux
bash install.sh --register-antigravity
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\install.ps1 -RegisterAntigravity
```

*(Antigravity loads MCP Apps as plugins under `~/.gemini/config/plugins/sketchpad/`. The tools activate automatically starting on the next turn without restarting.)*

**Claude Desktop / VS Code / Any JSON MCP Host (Inline MCP App):**

```bash
# macOS / Linux — merges mcpServers.sketchpad cleanly without overwriting sibling servers
bash install.sh --write-config "/path/to/mcp_config.json"
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\install.ps1 -WriteConfig "C:\path\to\mcp_config.json"
```

**CLI MCP Hosts Without Inline UI (Claude Code, Codex CLI, Cursor, Gemini CLI):**

Pass `--window-mode` / `-WindowMode` when merging JSON configs, or configure `SKETCHPAD_MODE=window` directly:

```json
{
  "mcpServers": {
    "sketchpad": {
      "command": "python3",
      "args": ["-u", "/ABSOLUTE/PATH/TO/sketchpad/sketchpad_mcp.py"],
      "env": {
        "SKETCHPAD_MODE": "window"
      }
    }
  }
}
```

*(On Windows, use `"command": "python"` and `"C:\\ABSOLUTE\\PATH\\TO\\sketchpad\\sketchpad_mcp.py"`. For CLI registration commands like `claude mcp add` or `codex mcp add`, translate `command`, `args`, and `SKETCHPAD_MODE=window` into the host's native syntax.)*

You can also launch a standalone pad directly from any terminal (with a post-send `Copy PNG` button for web chats without MCP):

```bash
python3 sketchpad_mcp.py --open
```

### 4. Wire the Agent Skill (Recommended)

`skills/sketchpad/` follows the standard `SKILL.md` layout (plus `agents/openai.yaml`). It instructs the agent to:

1. Open `sketch_open` pre-filled with `project`, short `context`, and `reference_image_path` whenever sketching is requested or motion/angle/VFX intent is ambiguous.
2. Always call `sketch_read` and **visually inspect** the returned contact-sheet PNG (including opening any host-offloaded PNG file path via `read_file`—never guessing strokes from JSON alone).
3. Immediately call `sketch_catalog` on every uncataloged sketch (`needs_catalog: true`) without asking the user to name it.
4. Confirm the interpreted movement/timing/VFX in 2–5 short lines before mutating code or assets.
5. Search via `sketch_search` and reopen prior editable sketches via `sketch_open(sketch_id=...)` as linked versions.

- If the host supports skills, symlink or copy `skills/sketchpad` into the host's skills folder (for example `~/.gemini/config/skills/sketchpad`, `~/.claude/skills/sketchpad`, `~/.codex/skills/sketchpad`, or `~/.agents/skills/sketchpad`).
- If the host does not load `SKILL.md` natively, copy the 5 rules from `skills/sketchpad/SKILL.md` into project instructions.

### 5. Run Verification

```bash
python3 sketchpad_mcp.py --self-check
python3 -W error -m unittest discover -s tests -p "test_*.py" -v
```

All 6 test groups (unit, security, state immutability, fallback HTTP, NDJSON/`Content-Length` stdio framing, and real subprocess EOF exit) should pass with zero warnings.

---

## Unified 4-Tool MCP Contract

| Tool | Required Args | Optional Args | Behavior |
|---|---|---|---|
| `sketch_open` | — | `sketch_id`, `project`, `context`, `reference_image_path`, `fps` (`8`), `mode` (`"inline"`\|`"window"`) | Non-blocking open of a blank flipbook inline above chat (or local window in `window` mode), or versioned reopen of an existing `sketch_id` as `vN+1` |
| `sketch_read` | — | `action` (`"read"`\|`"inbox"`), `sketch_id`, `frame_start`, `frame_end`, `max_edge` (`1440`) | Returns contact-sheet PNG + lean vector motion summary (`needs_catalog`), zoomed frame slice, or uncataloged inbox list |
| `sketch_catalog` | `sketch_id`, `title`, `summary` | `project`, `category`, `tags`, `frame_summaries` | Persists AI-assigned title, project, category (`animation`\|`vfx`\|`pose`\|`camera`\|`layout`\|`other`), search tags, and per-frame summaries |
| `sketch_search` | — | `action` (`"search"`\|`"history"`), `sketch_id`, `query`, `project`, `category`, `include_uncataloged` (`true`), `limit` (`15`) | Searches non-dismissed sketches by keyword/project/category or inspects full parent-to-child version history |

Hidden app-only tools (`_meta.ui.visibility: ["app"]`): `_sketch_state` (reload-safe lock/draft restoration), `_sketch_autosave` (debounced persistence & silent dismiss), `_sketch_submit` (atomic vector lock + contact-sheet PNG render).

### Canvas Controls & Shortcuts

| Action | Control / Shortcut |
|---|---|
| 4 semantic ink colors | `1` Base/Pose (charcoal) · `2` Motion/Path (blue) · `3` VFX/Zone (red) · `4` Angle/Note (green) |
| Erase / Undo / Redo | `E` or stylus tail/barrel button · `Ctrl+Z` / `Ctrl+Y` (`Cmd+Z` / `Cmd+Shift+Z`) |
| Flipbook frames (max 9) | `+` or `N` add blank frame · `Shift++` or `Shift+N` duplicate current frame · `←` / `→` switch frame · `×` delete active frame |
| Playback & onion-skin | `Space` or `▶` Play/Stop loop · FPS pill cycles `4 → 8 → 12 → 16 → 24 fps` (previous frame shows at 22% opacity while editing) |
| Reference underlay | Passed via `reference_image_path` or pasted via `Ctrl+V` (28% opacity; `× Ref` clears) |
| Finish or dismiss | `Send` locks/renders sheet, wakes chat, and collapses into `Sketch sent` · `Close` hides unwanted prompt into `Sketch closed` silently |

---

## Architecture, Security & Storage

- **Pen-tablet performance:** Uses Pointer Events + `getCoalescedEvents()` with O(1) offscreen `backdrop + onion-skin` and `committedInk` caches coalesced on `requestAnimationFrame` (zero layout queries inside `pointermove`, zero DOM pill recreation during 24 FPS playback).
- **Deterministic rendering:** `render.py` precomputes reference underlays once per sheet, caches TrueType fonts, applies adaptive quadratic Bézier smoothing matching `<canvas>`, and produces crisp adaptive grids (`1×1` through `3×3`) with microsecond-ordered SQLite records.
- **Hardened local trust boundaries:**
  - Inline MCP App runs under CSP `default-src 'none'` with zero external requests.
  - Loopback window fallback binds strictly to `127.0.0.1:0`, validates `Host` against DNS rebinding, authenticates API routes with a 192-bit token verified via `hmac.compare_digest` (stored in tab-scoped `sessionStorage` so F5 reload works), validates/escapes `sid` against XSS, and sends strict CSP + `nosniff` headers.
  - Finalized sketches (`submitted`/`dismissed`) are immutable on the server, blank submits are rejected server-side, `NaN`/`Infinity` coordinates are dropped, symlinks/junctions are rejected, and decoded reference images are capped at 40 megapixels.
- **Local data directory (`SKETCHPAD_DATA_DIR` overrides):**
  - **Windows:** `%LOCALAPPDATA%\sketchpad-mcp\`
  - **macOS:** `~/Library/Application Support/sketchpad-mcp/`
  - **Linux:** `${XDG_DATA_HOME:-~/.local/share}/sketchpad-mcp/`

---

## Repository Layout

```text
sketchpad/
├── README.md                     # User + Agent Installation Playbook, contract, and architecture
├── llms.txt                      # Compact machine-readable overview and install index for LLMs
├── LICENSE                       # MIT License
├── .gitattributes                # Enforces LF line endings on *.sh across Windows/macOS/Linux
├── install.sh                    # macOS/Linux verifier + Antigravity plugin & JSON config merger
├── install.ps1                   # Windows verifier + Antigravity plugin & JSON config merger
├── sketchpad_mcp.py              # Main stdio MCP server + mtime-cached UI loader + --open CLI
├── schema.py                     # 4 public tools + 3 hidden app-only tools schema
├── store.py                      # SQLite WAL catalog, atomic transactions, and version lineage
├── render.py                     # Quadratic-smoothed Pillow contact-sheet renderer + motion summary
├── vector_io.py                  # Finite vector sanitizer, 40 MP bomb guard, and inline ref encoder
├── fallback_http.py              # Hardened 127.0.0.1 window fallback for CLI MCP hosts
├── assets/demo.gif               # End-to-end demo animation
├── ui/
│   ├── app.html                  # Pre-built single-file SEP-1865 MCP App bundle
│   ├── build_ui.py               # Reproducible esbuild single-file bundler
│   └── src/                      # Modular UI sources (app.js, bridge.js, canvas.js, template.html)
├── skills/sketchpad/
│   ├── SKILL.md                  # Portable Agent Skill instructions
│   └── agents/openai.yaml        # Skill display metadata
└── tests/
    └── test_sketchpad_mcp.py     # Automated unit, security, HTTP fallback, and stdio/EOF tests
```

### Rebuilding `ui/app.html` After UI Edits

`ui/app.html` is committed pre-built so users never need Node.js. If you edit `ui/src/*`, install `@modelcontextprotocol/ext-apps` and `esbuild` in any temporary directory outside the repo and run:

```bash
python3 ui/build_ui.py --node-modules=/path/to/temp/node_modules
```

---

## Author

Built by **Julio Lena**. I also build indie games, apps, and write technical books on solo software and game development at [quietmage.com](https://quietmage.com).

Updates and technical notes on [X (@JulioLena)](https://x.com/JulioLena) and [LinkedIn](https://www.linkedin.com/in/julio-lena-dev/).

---

## License

MIT — see [LICENSE](LICENSE).
