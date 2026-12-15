"""Local SQLite catalog and atomic versioned vector store for Sketchpad MCP."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from PIL import Image

from vector_io import (
    ALLOWED_CATEGORIES, ALLOWED_REF_EXTS, MAX_FRAMES_PER_SHEET, MAX_REF_BYTES,
    atomic_write_bytes, default_data_dir, default_vector, is_link_or_junction,
    new_sketch_id, safe_int, sanitize_vector, utc_now_iso, validate_sketch_id,
    verify_image_pixels,
)

__all__ = ["ALLOWED_CATEGORIES", "MAX_FRAMES_PER_SHEET", "SketchStore", "default_data_dir", "sanitize_vector"]

FINALIZED_STATUSES = ("submitted", "dismissed")


class SketchStore:
    def __init__(self, data_dir: Path | None = None) -> None:
        self.root = (data_dir or default_data_dir()).resolve()
        self.sketches_dir = self.root / "sketches"
        self.db_path = self.root / "catalog.db"
        self.sketches_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sketches (
                    id TEXT PRIMARY KEY,
                    parent_id TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    title TEXT NOT NULL DEFAULT '',
                    project TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'other',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    summary TEXT NOT NULL DEFAULT '',
                    frame_summaries_json TEXT NOT NULL DEFAULT '[]',
                    context TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'draft',
                    catalog_status TEXT NOT NULL DEFAULT 'uncataloged',
                    fps INTEGER NOT NULL DEFAULT 8,
                    frame_count INTEGER NOT NULL DEFAULT 1,
                    channels_used_json TEXT NOT NULL DEFAULT '[]',
                    vector_path TEXT NOT NULL,
                    sheet_path TEXT NOT NULL DEFAULT '',
                    ref_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sketches_status ON sketches(status, catalog_status, updated_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sketches_project ON sketches(project, updated_at DESC)")

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["frame_summaries"] = json.loads(d.pop("frame_summaries_json", "[]") or "[]")
        d["channels_used"] = json.loads(d.pop("channels_used_json", "[]") or "[]")
        return d

    def _fetch_one(self, conn: sqlite3.Connection, sid: str) -> dict[str, Any] | None:
        row = conn.execute("SELECT * FROM sketches WHERE id=?", (sid,)).fetchone()
        return self._row_to_dict(row) if row else None

    def _save_ref_image(self, sid: str, img: Image.Image) -> str:
        verify_image_pixels(img)
        dst = self.sketches_dir / sid / "ref.png"
        rgba = img.convert("RGBA")
        if max(rgba.size) > 1600:
            rgba.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        rgba.save(out, format="PNG", optimize=True)
        atomic_write_bytes(dst, out.getvalue())
        return str(dst)

    def ingest_reference_image(self, sketch_id: str, source_path: str) -> str:
        sid = validate_sketch_id(sketch_id)
        src = Path(source_path).expanduser()
        if not src.exists() or not src.is_file() or is_link_or_junction(src):
            raise ValueError("Reference image must be an existing regular file")
        if src.suffix.lower() not in ALLOWED_REF_EXTS:
            raise ValueError(f"Unsupported reference image extension: {src.suffix}")
        if src.stat().st_size > MAX_REF_BYTES:
            raise ValueError("Reference image exceeds 25 MB limit")
        with Image.open(src) as im:
            return self._save_ref_image(sid, im)

    def ingest_reference_bytes(self, sketch_id: str, raw_bytes: bytes) -> str:
        sid = validate_sketch_id(sketch_id)
        if len(raw_bytes) > MAX_REF_BYTES:
            raise ValueError("Reference image exceeds 25 MB limit")
        with self._connect() as conn:
            rec = self._fetch_one(conn, sid)
            if not rec:
                raise ValueError(f"Sketch not found: {sid}")
            if rec["status"] in FINALIZED_STATUSES:
                raise ValueError(f"Sketch is already {rec['status']}")
            with Image.open(io.BytesIO(raw_bytes)) as im:
                dst = self._save_ref_image(sid, im)
            conn.execute("UPDATE sketches SET ref_path=?, updated_at=? WHERE id=?", (dst, utc_now_iso(), sid))
        return dst

    def clear_reference(self, sketch_id: str) -> None:
        sid = validate_sketch_id(sketch_id)
        with self._connect() as conn:
            rec = self._fetch_one(conn, sid)
            if not rec:
                raise ValueError(f"Sketch not found: {sid}")
            if rec["status"] in FINALIZED_STATUSES:
                raise ValueError(f"Sketch is already {rec['status']}")
            dst = self.sketches_dir / sid / "ref.png"
            if dst.exists():
                dst.unlink(missing_ok=True)
            conn.execute("UPDATE sketches SET ref_path='', updated_at=? WHERE id=?", (utc_now_iso(), sid))

    def create_or_reopen(self, *, sketch_id: str | None = None, project: str = "", context: str = "", reference_image_path: str | None = None, fps: int = 8) -> tuple[dict[str, Any], dict[str, Any]]:
        now = utc_now_iso()
        new_id = new_sketch_id()
        with self._connect() as conn:
            if sketch_id:
                parent = self._fetch_one(conn, validate_sketch_id(sketch_id))
                if parent is None:
                    raise ValueError(f"Sketch not found: {sketch_id}")
                version = int(parent["version"]) + 1
                vp = Path(parent["vector_path"])
                vec = sanitize_vector(json.loads(vp.read_text(encoding="utf-8"))) if vp.is_file() else default_vector(parent.get("fps", 8))
                vec_path = self.sketches_dir / new_id / f"v{version}.json"
                atomic_write_bytes(vec_path, json.dumps(vec, ensure_ascii=True).encode("utf-8"))
                ref_src = reference_image_path or (parent.get("ref_path") if parent.get("ref_path") and Path(parent["ref_path"]).is_file() else None)
                ref_path = self.ingest_reference_image(new_id, ref_src) if ref_src else ""
                row_vals = (
                    new_id, parent["id"], version, parent["title"], project or parent["project"],
                    parent["category"], json.dumps(parent["tags"]), parent["summary"],
                    json.dumps(parent["frame_summaries"]), context or parent["context"],
                    vec["fps"], len(vec["frames"]), json.dumps(parent["channels_used"]),
                    str(vec_path), ref_path, now, now,
                )
            else:
                vec = default_vector(fps=fps)
                vec_path = self.sketches_dir / new_id / "v1.json"
                atomic_write_bytes(vec_path, json.dumps(vec, ensure_ascii=True).encode("utf-8"))
                ref_path = self.ingest_reference_image(new_id, reference_image_path) if reference_image_path else ""
                row_vals = (
                    new_id, None, 1, "", str(project or "").strip(), "other", "[]", "", "[]",
                    str(context or "").strip(), vec["fps"], 1, "[]", str(vec_path), ref_path, now, now,
                )
            conn.execute(
                """
                INSERT INTO sketches (
                    id, parent_id, version, title, project, category, tags_json, summary,
                    frame_summaries_json, context, status, catalog_status, fps, frame_count,
                    channels_used_json, vector_path, sheet_path, ref_path, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 'uncataloged', ?, ?, ?, ?, '', ?, ?, ?)
                """,
                row_vals,
            )
            created = self._fetch_one(conn, new_id)
        return created, vec  # type: ignore[return-value]

    def get_sketch(self, sketch_id: str) -> dict[str, Any] | None:
        sid = validate_sketch_id(sketch_id)
        with self._connect() as conn:
            return self._fetch_one(conn, sid)

    def load_vector(self, sketch_id: str) -> dict[str, Any]:
        rec = self.get_sketch(sketch_id)
        if not rec:
            raise ValueError(f"Sketch not found: {sketch_id}")
        vp = Path(rec["vector_path"])
        if not vp.is_file():
            return default_vector(rec.get("fps", 8))
        return sanitize_vector(json.loads(vp.read_text(encoding="utf-8")))

    def save_vector(self, sketch_id: str, vector: dict[str, Any], *, submitted: bool = False, dismissed: bool = False, sheet_path: str | None = None) -> dict[str, Any]:
        sid = validate_sketch_id(sketch_id)
        clean = sanitize_vector(vector)
        channels = sorted({st["channel"] for fr in clean["frames"] for st in fr["strokes"] if not st["erase"]})
        with self._connect() as conn:
            rec = self._fetch_one(conn, sid)
            if not rec:
                raise ValueError(f"Sketch not found: {sid}")
            if rec["status"] in FINALIZED_STATUSES:
                raise ValueError(f"Sketch is already {rec['status']}")
            atomic_write_bytes(Path(rec["vector_path"]), json.dumps(clean, ensure_ascii=True).encode("utf-8"))
            status = "submitted" if submitted else ("dismissed" if dismissed else rec["status"])
            sp = sheet_path if sheet_path is not None else rec["sheet_path"]
            conn.execute(
                "UPDATE sketches SET fps=?, frame_count=?, channels_used_json=?, status=?, sheet_path=?, updated_at=? WHERE id=?",
                (clean["fps"], len(clean["frames"]), json.dumps(channels), status, sp, utc_now_iso(), sid),
            )
            return self._fetch_one(conn, sid)  # type: ignore[return-value]

    def catalog_sketch(self, sketch_id: str, *, title: str, project: str = "", category: str = "other", tags: list[str] | None = None, summary: str = "", frame_summaries: list[str] | None = None) -> dict[str, Any]:
        sid = validate_sketch_id(sketch_id)
        cat = str(category or "other").strip().lower()
        if cat not in ALLOWED_CATEGORIES:
            cat = "other"
        clean_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()][:12]
        clean_fs = [str(s).strip() for s in (frame_summaries or []) if str(s).strip()][:MAX_FRAMES_PER_SHEET]
        with self._connect() as conn:
            if not self._fetch_one(conn, sid):
                raise ValueError(f"Sketch not found: {sid}")
            conn.execute(
                """
                UPDATE sketches
                SET title=?, project=?, category=?, tags_json=?, summary=?,
                    frame_summaries_json=?, catalog_status='cataloged', updated_at=?
                WHERE id=?
                """,
                (str(title or "").strip()[:120], str(project or "").strip()[:120], cat, json.dumps(clean_tags), str(summary or "").strip()[:1200], json.dumps(clean_fs), utc_now_iso(), sid),
            )
            return self._fetch_one(conn, sid)  # type: ignore[return-value]

    def list_inbox(self, limit: int = 10) -> list[dict[str, Any]]:
        lim = safe_int(limit, 10, 1, 50)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sketches WHERE status='submitted' AND catalog_status='uncataloged' ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                (lim,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def latest_submitted(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sketches WHERE status='submitted' ORDER BY updated_at DESC, rowid DESC LIMIT 1").fetchone()
        return self._row_to_dict(row) if row else None

    def search_sketches(self, *, query: str = "", project: str = "", category: str = "", include_uncataloged: bool = True, limit: int = 15) -> list[dict[str, Any]]:
        clauses = ["status != 'dismissed'"]
        params: list[Any] = []
        if not include_uncataloged:
            clauses.append("catalog_status='cataloged'")
        if project.strip():
            clauses.append("LOWER(project) LIKE ?")
            params.append(f"%{project.strip().lower()}%")
        if category.strip():
            clauses.append("LOWER(category)=?")
            params.append(category.strip().lower())
        if query.strip():
            q = f"%{query.strip().lower()}%"
            clauses.append("(LOWER(title) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(tags_json) LIKE ? OR LOWER(context) LIKE ?)")
            params.extend([q, q, q, q])
        params.append(safe_int(limit, 15, 1, 50))
        sql = f"SELECT * FROM sketches WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, rowid DESC LIMIT ?"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_history(self, sketch_id: str) -> list[dict[str, Any]]:
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        with self._connect() as conn:
            cur = self._fetch_one(conn, validate_sketch_id(sketch_id))
            while cur and cur["id"] not in seen and len(chain) < 32:
                chain.append(cur)
                seen.add(cur["id"])
                cur = self._fetch_one(conn, validate_sketch_id(cur["parent_id"])) if cur.get("parent_id") else None
        chain.reverse()
        return chain
