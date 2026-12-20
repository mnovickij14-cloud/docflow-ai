from contextlib import contextmanager
import os
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from .demo import SAMPLES, sample
from .models import Document, audit
from . import prices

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
        db.execute("CREATE TABLE IF NOT EXISTS telegram_updates (update_id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
        from .workspace import init_schema
        init_schema(db)
        prices.init_schema(db)
        for id in SAMPLES:
            _insert(db, id, "demo", sample(id), "Демо-приклад", "2026-12-19T09:00:00+00:00")
        # Migration snapshots old records once; later reference changes never rewrite historical audits.
        for row in db.execute("SELECT d.* FROM documents d LEFT JOIN document_price_audits a ON a.doc_id=d.id WHERE a.doc_id IS NULL").fetchall():
            _price_snapshot(db, row["id"], row["mode"], Document.model_validate_json(row["data"]))


def _insert(db, id, mode, doc, source, created):
    db.execute("INSERT OR IGNORE INTO documents VALUES (?, ?, ?, ?, ?)",
               (id, mode, doc.model_dump_json(), source, created))


def _price_snapshot(db, id, mode, doc):
    result=prices.price_audit(doc, prices.get_prices(db, mode))
    db.execute("INSERT OR IGNORE INTO document_price_audits VALUES (?,?)", (id,json.dumps(result,ensure_ascii=False)))


def save(id: str, doc: Document, source: str):
    with connection() as db:
        cursor = db.execute("INSERT OR IGNORE INTO documents VALUES (?, ?, ?, ?, ?)",
                            (id, "live", doc.model_dump_json(), source, datetime.now(timezone.utc).isoformat()))
        if cursor.rowcount:
            _price_snapshot(db,id,"live",doc)
            from .workspace import append_activity
            append_activity(db, id, "processed", "Документ оброблено AI.")
    return get(id, "live")


def record(row):
    doc = Document.model_validate_json(row["data"])
    price_result=json.loads(row["price_result"]) if row["price_result"] else prices.price_audit(doc, [])
    return {"id": row["id"], "mode": row["mode"], "source_name": row["source_name"], "created_at": row["created_at"],
            **doc.model_dump(mode="json"), "ai_warnings": doc.audit_warnings, "math_warnings": audit(doc), "price_audit":price_result, "math_discrepancy":prices.math_amount(doc), "price_warnings":price_result["warnings"],
            "audit_warnings": list(dict.fromkeys(audit(doc) + doc.audit_warnings + price_result["warnings"]))}


def get(id: str, mode: str):
    with connection() as db:
        row = db.execute("SELECT d.*,a.result AS price_result FROM documents d LEFT JOIN document_price_audits a ON a.doc_id=d.id WHERE d.id=? AND d.mode=?", (id, mode)).fetchone()
    return record(row) if row else None


def list_docs(mode: str):
    with connection() as db:
        rows = db.execute("SELECT d.*,a.result AS price_result FROM documents d LEFT JOIN document_price_audits a ON a.doc_id=d.id WHERE d.mode=? ORDER BY d.created_at DESC, d.id LIMIT 500", (mode,)).fetchall()
    return [record(row) for row in rows]


def analytics(mode):
    from decimal import Decimal
    with connection() as db:
        records=db.execute("SELECT d.*,a.result AS price_result FROM documents d LEFT JOIN document_price_audits a ON a.doc_id=d.id WHERE d.mode=?", (mode,)).fetchall()
    sums={}
    for row in records:
        doc=record(row)
        if not doc["currency"]:
            continue
        entry=sums.setdefault(doc["currency"],{"math":Decimal(0),"price":Decimal(0)})
        entry["math"]+=Decimal(doc["math_discrepancy"])
        entry["price"]+=Decimal(doc["price_audit"]["overpayment"])
    return {"count":len(records),"currencies":{c:{k:str(v.quantize(Decimal(".01"))) for k,v in s.items()} for c,s in sums.items()}}
