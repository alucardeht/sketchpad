#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MCP_SCRIPT="$SCRIPT_DIR/sketchpad_mcp.py"

REGISTER_ANTIGRAVITY=0
WRITE_CONFIG=""
WINDOW_MODE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --register-antigravity)
      REGISTER_ANTIGRAVITY=1
      shift
      ;;
    --write-config)
      WRITE_CONFIG="${2:-}"
      if [ -z "$WRITE_CONFIG" ]; then
        echo "Missing path for --write-config" >&2
        exit 2
      fi
      shift 2
      ;;
    --window-mode)
      WINDOW_MODE=1
      shift
      ;;
    *)
      echo "Unknown option: $1" >&2
      echo "Usage: $0 [--register-antigravity] [--write-config <path>] [--window-mode]" >&2
      exit 2
      ;;
  esac
done

PYTHON_BIN="$(command -v python3)"
"$PYTHON_BIN" -c "import PIL" 2>/dev/null || {
  echo "Pillow is required. Install with: python3 -m pip install --user Pillow" >&2
  exit 1
}

"$PYTHON_BIN" "$MCP_SCRIPT" --version
"$PYTHON_BIN" "$MCP_SCRIPT" --self-check

if [ "$REGISTER_ANTIGRAVITY" -eq 1 ]; then
  PLUGIN_DIR="$HOME/.gemini/config/plugins/sketchpad"
  mkdir -p "$PLUGIN_DIR"
  "$PYTHON_BIN" - "$PYTHON_BIN" "$MCP_SCRIPT" "$PLUGIN_DIR" << 'PYEOF'
import json
import sys
from pathlib import Path

py_bin, script_path, plugin_dir = sys.argv[1], sys.argv[2], Path(sys.argv[3])
plugin_json = {
    "name": "sketchpad",
    "displayName": "Sketchpad",
    "version": "0.1.0",
    "description": "Minimal inline flipbook sketchpad MCP App for quick pen-tablet motion, angle, and VFX sketches with automatic AI cataloging.",
    "suggestedPrompts": [
        "Open the sketchpad so I can sketch a motion arc",
        "Read my latest sketch and confirm the movement",
        "Search my saved sketches and reopen one to edit",
    ],
}
mcp_json = {"mcpServers": {"sketchpad": {"command": py_bin, "args": ["-u", script_path]}}}
(plugin_dir / "plugin.json").write_text(json.dumps(plugin_json, indent=2) + "\n", encoding="utf-8")
(plugin_dir / "mcp_config.json").write_text(json.dumps(mcp_json, indent=2) + "\n", encoding="utf-8")
print(f"Registered Antigravity MCP App plugin at {plugin_dir} -> {script_path}")
PYEOF
fi

if [ -n "$WRITE_CONFIG" ]; then
  "$PYTHON_BIN" - "$PYTHON_BIN" "$MCP_SCRIPT" "$WRITE_CONFIG" "$WINDOW_MODE" << 'PYEOF'
import json
import sys
from pathlib import Path

py_bin, script_path, cfg_raw, win_flag = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1"
cfg_path = Path(cfg_raw).expanduser()
cfg_path.parent.mkdir(parents=True, exist_ok=True)
data = {}
if cfg_path.is_file():
    raw = cfg_path.read_text(encoding="utf-8").strip()
    if raw:
        data = json.loads(raw)
servers = data.setdefault("mcpServers", {})
entry = {"command": py_bin, "args": ["-u", script_path]}
if win_flag:
    entry["env"] = {"SKETCHPAD_MODE": "window"}
servers["sketchpad"] = entry
cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
print(f"Merged mcpServers.sketchpad (windowMode={win_flag}) into {cfg_path}")
PYEOF
fi

if [ "$REGISTER_ANTIGRAVITY" -eq 0 ] && [ -z "$WRITE_CONFIG" ]; then
  cat << EOF
Antigravity (inline MCP App plugin):  bash install.sh --register-antigravity
JSON MCP host merge (inline):         bash install.sh --write-config /path/to/mcp_config.json
CLI MCP host merge (window fallback): bash install.sh --write-config /path/to/mcp_config.json --window-mode

Generic MCP JSON snippet:
{
  "mcpServers": {
    "sketchpad": {
      "command": "$PYTHON_BIN",
      "args": ["-u", "$MCP_SCRIPT"]
    }
  }
}
EOF
fi
