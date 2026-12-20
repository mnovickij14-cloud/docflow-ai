from contextlib import contextmanager
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from .demo import SAMPLES, sample
from .models import Document, audit

@contextmanager
def connection():
    path = Path(os.getenv("DATABASE_PATH", "data/docflow.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, mode TEXT NOT NULL, data TEXT NOT NULL,
            source_name TEXT NOT NULL, created_at TEXT NOT NULL)""")
        for id in SAMPLES:
            _insert(db, id, "demo", sample(id), "Демо-приклад", "2026-12-19T09:00:00+00:00")


def _insert(db, id, mode, doc, source, created):
    db.execute("INSERT OR IGNORE INTO documents VALUES (?, ?, ?, ?, ?)",
               (id, mode, doc.model_dump_json(), source, created))


def save(id: str, doc: Document, source: str):
    with connection() as db:
        _insert(db, id, "live", doc, source, datetime.now(timezone.utc).isoformat())
    return get(id, "live")


def record(row):
    doc = Document.model_validate_json(row["data"])
    return {"id": row["id"], "mode": row["mode"], "source_name": row["source_name"], "created_at": row["created_at"],
            **doc.model_dump(mode="json"), "ai_warnings": doc.audit_warnings, "math_warnings": audit(doc),
            "audit_warnings": list(dict.fromkeys(audit(doc) + doc.audit_warnings))}


def get(id: str, mode: str):
    with connection() as db:
        row = db.execute("SELECT * FROM documents WHERE id=? AND mode=?", (id, mode)).fetchone()
    return record(row) if row else None


def list_docs(mode: str):
    with connection() as db:
        rows = db.execute("SELECT * FROM documents WHERE mode=? ORDER BY created_at DESC, id LIMIT 500", (mode,)).fetchall()
    return [record(row) for row in rows]
