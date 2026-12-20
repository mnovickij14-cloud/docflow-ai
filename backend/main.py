from contextlib import asynccontextmanager
import hashlib
import hmac
import logging
import os
import threading
from pathlib import Path
from typing import Literal
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from . import storage, analyzer
from .demo import SAMPLES, sample_text
from .models import ProcessRequest, Selection
from .compare import compare
from .export import excel

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
log = logging.getLogger("docflow")
Mode = Literal["demo", "live"]
live_slots = threading.BoundedSemaphore(2)

@asynccontextmanager
async def lifespan(app):
    storage.init()
    yield

app = FastAPI(title="DocFlow AI", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "frontend"), name="static")

class BodyLimit:
    """Bound request size at ASGI layer, preserving the request body."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] == "POST":
            parts = bytearray()
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                parts.extend(msg.get("body", b""))
                if len(parts) > 7_300_000:
                    return await JSONResponse({"detail": "Запит завеликий."}, status_code=413)(scope, receive, send)
                if not msg.get("more_body", False):
                    break
            body = bytes(parts)
            original_receive = receive
            delivered = False
            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await original_receive()
            receive = replay

        async def secure_send(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                    (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"),
                ])
                if scope["path"].startswith("/api"):
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)
        await self.app(scope, receive, secure_send)

app.add_middleware(BodyLimit)


def authorize(mode, token):
    if mode == "live":
        secret = os.getenv("APP_TOKEN", "")
        if not os.getenv("ANTHROPIC_API_KEY") or not secret:
            raise HTTPException(503, "LIVE вимкнено: налаштуйте ANTHROPIC_API_KEY та APP_TOKEN.")
        if not token or not hmac.compare_digest(token.encode(), secret.encode()):
            raise HTTPException(401, "Потрібен коректний токен LIVE.")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "Некоректні параметри запиту."}, status_code=422)


@app.get("/")
def home():
    return FileResponse(ROOT / "frontend/index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "version": app.version, "live_available": bool(os.getenv("ANTHROPIC_API_KEY") and os.getenv("APP_TOKEN"))}


@app.get("/api/demo")
def demos():
    return [{"id": id, "title": d["vendor_name"], "text": sample_text(id), "type": d["doc_type"]} for id, d in SAMPLES.items()]


@app.get("/api/documents")
def documents(mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode, x_app_token)
    return storage.list_docs(mode)


@app.post("/api/process")
def process(data: ProcessRequest, x_app_token: str | None = Header(None)):
    authorize(data.mode, x_app_token)
    if data.mode == "demo":
        id = data.demo_id or next((k for k in SAMPLES if data.text == sample_text(k)), None)
        if id not in SAMPLES or data.file_base64 or data.filename or (data.text and data.text != sample_text(id)):
            raise HTTPException(400, "У DEMO виберіть один із трьох прикладів. Власні файли потребують LIVE.")
        return storage.get(id, "demo")
    if data.demo_id or bool(data.text) == bool(data.file_base64) or bool(data.filename) != bool(data.file_base64):
        raise HTTPException(400, "Надайте один текст або файл із назвою.")
    digest = hashlib.sha256((data.text or (data.filename + ":" + data.file_base64)).encode()).hexdigest()
    id = "live-" + digest
    existing = storage.get(id, "live")
    if existing:
        return existing
    if not live_slots.acquire(blocking=False):
        raise HTTPException(429, "AI зайнятий. Повторіть пізніше.")
    try:
        doc = analyzer.extract(data.text, data.filename, data.file_base64)
        return storage.save(id, doc, Path(data.filename).name if data.filename else "Текст заявки")
    except ValueError as exc:
        # Validation errors may include untrusted document contents; avoid echo.
        log.warning("Document validation failed: %s", type(exc).__name__)
        raise HTTPException(422, "Некоректний формат або структура документа.") from exc
    except Exception as exc:
        log.warning("Extraction failed: %s", type(exc).__name__)
        raise HTTPException(502, "AI не завершив обробку. Перевірте модель, баланс та формат.") from exc
    finally:
        live_slots.release()


@app.post("/api/compare")
def compare_endpoint(data: Selection, x_app_token: str | None = Header(None)):
    authorize(data.mode, x_app_token)
    if len(set(data.ids)) != len(data.ids):
        raise HTTPException(400, "Оберіть різні документи.")
    docs = [storage.get(id, data.mode) for id in data.ids]
    if any(d is None for d in docs):
        raise HTTPException(404, "Документ не знайдено.")
    result = compare(docs)
    result["ai_analysis"] = None
    if data.mode == "live":
        if not live_slots.acquire(blocking=False):
            raise HTTPException(429, "AI зайнятий.")
        try:
            result["ai_analysis"] = analyzer.compare_with_ai(result)
        except Exception:
            result["ai_warning"] = "AI недоступний; наведено локальне порівняння."
        finally:
            live_slots.release()
    return result


@app.get("/api/export/excel")
def export(mode: Mode = "demo", id: str | None = None, x_app_token: str | None = Header(None)):
    authorize(mode, x_app_token)
    docs = storage.list_docs(mode) if not id else [storage.get(id, mode)]
    if any(d is None for d in docs):
        raise HTTPException(404, "Документ не знайдено.")
    return Response(excel(docs), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="docflow.xlsx"'})


@app.post("/api/webhook/{id}")
def webhook(id: str, mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode, x_app_token)
    doc = storage.get(id, mode)
    if not doc:
        raise HTTPException(404, "Документ не знайдено.")
    warnings = doc["audit_warnings"]
    return {"simulated": True, "destination": "CRM / 1C (локальна симуляція)", "status_code": 422 if warnings else 200,
            "message": "Потрібна ручна перевірка перед передачею." if warnings else "Симульовано успішний прийом JSON. Зовнішніх запитів немає.",
            "payload": {"event": "document.processed", "schema_version": 1, "document": doc}}
