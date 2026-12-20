"""Shared ingestion for web and Telegram. The transport authenticates callers."""
import hashlib
import threading
from pathlib import Path
from . import analyzer, storage
from .models import ProcessRequest

slots=threading.BoundedSemaphore(2)

class BusyError(RuntimeError):
    pass


def ingest(data: ProcessRequest, source=None):
    if data.mode!="live" or data.demo_id or bool(data.text)==bool(data.file_base64) or bool(data.filename)!=bool(data.file_base64):
        raise ValueError("Надайте один текст або файл із назвою.")
    # Keep v1 content-and-filename deduplication keys for existing records.
    digest=hashlib.sha256((data.text or (data.filename + ":" + data.file_base64)).encode()).hexdigest()
    id="live-"+digest
    existing=storage.get(id,"live")
    if existing:
        return existing
    if not slots.acquire(blocking=False):
        raise BusyError("AI зайнятий.")
    try:
        doc=analyzer.extract(data.text,data.filename,data.file_base64)
        return storage.save(id,doc,source or (Path(data.filename).name if data.filename else "Текст заявки"))
    finally:
        slots.release()
