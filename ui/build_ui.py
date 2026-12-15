#!/usr/bin/env python3
"""Bundle mcp/sketchpad/ui/src/app.js into single-file mcp/sketchpad/ui/app.html."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent
SRC_DIR = UI_DIR / "src"


def find_esbuild(node_modules: Path) -> str:
    candidates = [
        node_modules / ".bin" / ("esbuild.cmd" if sys.platform == "win32" else "esbuild"),
        node_modules / "@esbuild" / "win32-x64" / "esbuild.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    which = shutil.which("esbuild")
    if which:
        return which
    raise FileNotFoundError("esbuild not found; pass --node-modules=<path>")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    nm_arg = next((a.split("=", 1)[1] for a in args if a.startswith("--node-modules=")), "")
    node_modules = Path(nm_arg).resolve() if nm_arg else (UI_DIR / "node_modules")
    esbuild = find_esbuild(node_modules)

    env = os.environ.copy()
    env["NODE_PATH"] = str(node_modules)
    cmd = [
        esbuild,
        str(SRC_DIR / "app.js"),
        "--bundle",
        "--format=iife",
        "--target=es2022",
        "--minify",
    ]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr or proc.stdout)
        return proc.returncode

    bundle_js = proc.stdout.replace("</script", "<\\/script")
    tpl = (SRC_DIR / "template.html").read_text(encoding="utf-8")
    marker = "/*__SKETCHPAD_BUNDLE__*/"
    if marker not in tpl:
        raise ValueError(f"Missing {marker} placeholder in template.html")
    out_html = tpl.replace(marker, bundle_js, 1)
    out_path = UI_DIR / "app.html"
    out_path.write_bytes(out_html.encode("utf-8"))
    print(f"Built {out_path} ({len(out_html.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
