"""MCP tool and resource schema definitions for Sketchpad MCP."""

from __future__ import annotations

from typing import Any

from vector_io import ALLOWED_CATEGORIES

SERVER_NAME = "sketchpad"
SERVER_VERSION = "0.1.0"
APP_URI = "ui://sketchpad/app.html"
APP_MIME = "text/html;profile=mcp-app"

MODEL_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "sketch_open",
        "title": "Open Sketchpad",
        "description": (
            "Open the minimal inline flipbook sketchpad above the chat (or reopen an existing sketch_id as a linked new version). "
            "Non-blocking: returns immediately so the user can draw frames and press Send. "
            "Pass context, project, and optional reference_image_path when available."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sketch_id": {"type": "string", "description": "Optional existing sketch_id to reopen as an editable new version"},
                "project": {"type": "string", "description": "Optional project or workspace name"},
                "context": {"type": "string", "description": "Short context label shown subtly on the canvas footer"},
                "reference_image_path": {"type": "string", "description": "Optional local PNG/JPG image path shown translucent behind the canvas"},
                "fps": {"type": "integer", "description": "Playback preview FPS (default 8, 1..30)"},
                "mode": {"type": "string", "enum": ["inline", "window"], "description": "Default 'inline' MCP App; use 'window' on CLI-only hosts without MCP App UI"},
            },
        },
        "_meta": {"ui": {"resourceUri": APP_URI}},
    },
    {
        "name": "sketch_read",
        "title": "Read Sketch",
        "description": (
            "Read a submitted sketch contact sheet PNG + lean vector motion summary, or list uncataloged inbox sketches (action='inbox'). "
            "Defaults to the latest submitted sketch when sketch_id is omitted. Pass frame_start/frame_end for a zoomed slice."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "inbox"], "description": "Default 'read'; use 'inbox' to list uncataloged sketches"},
                "sketch_id": {"type": "string", "description": "Sketch ID to read (defaults to latest submitted)"},
                "frame_start": {"type": "integer", "description": "Optional 1-based first frame for zoomed slice"},
                "frame_end": {"type": "integer", "description": "Optional 1-based last frame for zoomed slice"},
                "max_edge": {"type": "integer", "description": "Longest edge px for contact sheet (default 1440)"},
            },
        },
    },
    {
        "name": "sketch_catalog",
        "title": "Catalog Sketch",
        "description": (
            "Automatically name, classify, tag, and summarize a sketch in the local catalog after reading it. "
            "Always call this immediately after reading any uncataloged sketch."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sketch_id": {"type": "string", "description": "Sketch ID to catalog"},
                "title": {"type": "string", "description": "Clear short title describing the sketched motion/effect"},
                "project": {"type": "string", "description": "Owning project or workspace name"},
                "category": {"type": "string", "enum": list(ALLOWED_CATEGORIES), "description": "Primary category"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Short search tags"},
                "summary": {"type": "string", "description": "Concise objective summary of motion, timing, angles, or VFX"},
                "frame_summaries": {"type": "array", "items": {"type": "string"}, "description": "Optional per-frame short descriptions"},
            },
            "required": ["sketch_id", "title", "summary"],
        },
    },
    {
        "name": "sketch_search",
        "title": "Search Sketches",
        "description": "Search the local sketch catalog by query, project, or category, or inspect version history (action='history').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["search", "history"], "description": "Default 'search'"},
                "sketch_id": {"type": "string", "description": "Required when action='history'"},
                "query": {"type": "string", "description": "Keyword filter across title, summary, tags, and context"},
                "project": {"type": "string", "description": "Filter by project name"},
                "category": {"type": "string", "enum": list(ALLOWED_CATEGORIES)},
                "include_uncataloged": {"type": "boolean", "description": "Default true"},
                "limit": {"type": "integer", "description": "Max results (default 15)"},
            },
        },
    },
]

APP_ONLY_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "_sketch_state",
        "description": "App-only state fetch to preserve submitted lock or autosaved strokes on iframe reload.",
        "inputSchema": {
            "type": "object",
            "properties": {"sketch_id": {"type": "string"}},
            "required": ["sketch_id"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "_sketch_autosave",
        "description": "App-only eager vector autosave.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sketch_id": {"type": "string"},
                "vector": {"type": "object"},
                "ref_data_url": {"type": "string"},
                "clear_ref": {"type": "boolean"},
                "dismissed": {"type": "boolean"},
            },
            "required": ["sketch_id"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "_sketch_submit",
        "description": "App-only final submit that saves vector and renders contact sheet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sketch_id": {"type": "string"},
                "vector": {"type": "object"},
            },
            "required": ["sketch_id", "vector"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]

ALL_TOOLS_SCHEMA = [*MODEL_TOOLS_SCHEMA, *APP_ONLY_TOOLS_SCHEMA]
