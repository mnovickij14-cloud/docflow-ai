from contextlib import asynccontextmanager
import asyncio
import hmac
import logging
import os
from pathlib import Path
from typing import Literal
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from . import storage, analyzer, workspace, prices, webhook as webhook_module, ingestion
from . import telegram_bot, contracts, approvals
from .demo import SAMPLES, sample_text
from .models import ProcessRequest, Selection
from .compare import compare
from .export import excel

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
log = logging.getLogger("docflow")
Mode = Literal["demo", "live"]
live_slots = ingestion.slots

@asynccontextmanager
async def lifespan(app):
    storage.init()
    await asyncio.to_thread(telegram_bot.configure_render_webhook, True)
    yield

app = FastAPI(title="DocFlow AI", version="2.2.0", lifespan=lifespan, docs_url=None, redoc_url=None)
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
    try:
        return ingestion.ingest(data)
    except ingestion.BusyError as exc:
        raise HTTPException(429, "AI зайнятий. Повторіть пізніше.") from exc
    except ValueError as exc:
        log.warning("Document validation failed: %s", type(exc).__name__)
        raise HTTPException(422, "Некоректний формат або структура документа.") from exc
    except Exception as exc:
        log.warning("Extraction failed: %s", type(exc).__name__)
        raise HTTPException(502, "AI не завершив обробку. Перевірте модель, баланс та формат.") from exc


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
def webhook(id: str, mode: Mode = "demo", x_app_token: str | None = Header(None), destination: Literal["default", "sheets", "crm"] = "default"):
    authorize(mode, x_app_token)
    doc = storage.get(id, mode)
    if not doc:
        raise HTTPException(404, "Документ не знайдено.")
    if mode=="live" and workspace.snapshot(mode)["stages"].get(id)=="rejected":
        raise HTTPException(409,"Відхилений документ не можна передати.")
    result=webhook_module.deliver(doc,mode,destination=destination)
    if mode=="live":
        with storage.connection() as db:
            workspace.append_activity(db,id,"webhook",f"{result['destination']}: {result['status_code']} · {result['message']}")
    return result


@app.get("/api/workspace")
def workspace_endpoint(mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode, x_app_token)
    return workspace.snapshot(mode)


@app.post("/api/workspace/action")
def workspace_action(action: workspace.WorkspaceAction, x_app_token: str | None = Header(None)):
    authorize(action.mode, x_app_token)
    try:
        return workspace.apply(action)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except workspace.WorkspaceError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/reference-prices")
def reference_prices(mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode,x_app_token)
    with storage.connection() as db:
        return prices.get_prices(db,mode)


@app.post("/api/reference-prices")
def set_reference_prices(data: prices.PriceRequest, x_app_token: str | None = Header(None)):
    authorize(data.mode,x_app_token)
    if data.mode=="demo":
        raise HTTPException(400,"DEMO-прайс доступний лише для читання. Для запису потрібен LIVE.")
    with storage.connection() as db:
        prices.upsert(db,data.mode,data.rows)
    return {"imported":len(data.rows)}


@app.post("/api/reference-prices/import")
def import_reference_prices(data: prices.PriceImport, x_app_token: str | None = Header(None)):
    authorize(data.mode,x_app_token)
    try:
        rows=prices.parse_file(data.filename,data.file_base64)
    except Exception as exc:
        raise HTTPException(422,"Прайс не імпортовано: перевірте формат, колонки та значення.") from exc
    if data.mode=="demo":
        return {"imported":0,"preview":[r.model_dump(mode="json") for r in rows]}
    with storage.connection() as db:
        prices.upsert(db,data.mode,rows)
    return {"imported":len(rows)}


@app.get("/api/analytics")
def analytics(mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode,x_app_token)
    return storage.analytics(mode)


@app.get("/api/integrations/status")
def integration_status(mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode,x_app_token)
    targets=webhook_module.status() if mode=="live" else {k:False for k in webhook_module.DESTINATIONS}
    return {"webhook_configured":targets["default"], "destinations":targets,
            "crm_api_configured":bool(mode=="live" and os.getenv("CRM_READ_TOKEN")),
            "telegram_configured":bool(mode=="live" and os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_ALLOWED_CHAT_IDS")),
            "telegram_webhook_configured":bool(mode=="live" and os.getenv("TELEGRAM_WEBHOOK_SECRET"))}


def authorize_crm(token):
    secret=os.getenv("CRM_READ_TOKEN", "")
    if not secret:
        raise HTTPException(503,"CRM API не налаштовано.")
    if not token or not hmac.compare_digest(token.encode(),secret.encode()):
        raise HTTPException(401,"Потрібен токен CRM.")


@app.get("/api/integration/documents")
def crm_documents(x_crm_token: str | None = Header(None)):
    authorize_crm(x_crm_token)
    return {"schema_version":1,"documents":storage.list_docs("live")}


@app.get("/api/integration/documents/{id}")
def crm_document(id: str, x_crm_token: str | None = Header(None)):
    authorize_crm(x_crm_token)
    doc=storage.get(id,"live")
    if not doc:
        raise HTTPException(404,"Документ не знайдено.")
    return webhook_module.payload(doc)


@app.post("/api/telegram/webhook")
def telegram_update(update: dict, x_telegram_bot_api_secret_token: str | None = Header(None)):
    secret=os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    token=os.getenv("TELEGRAM_BOT_TOKEN", "")
    allowed={x.strip() for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()}
    if not secret or not token or not allowed or not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(503,"Telegram webhook не налаштовано.")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(x_telegram_bot_api_secret_token.encode(),secret.encode()):
        raise HTTPException(401,"Некоректний Telegram secret.")
    update_id=update.get("update_id")
    if type(update_id) is not int or update_id<0:
        raise HTTPException(422,"Некоректний update_id.")
    if not telegram_bot.authorized_update(update,allowed):
        return {"ok":True}
    with storage.connection() as db:
        db.execute("DELETE FROM telegram_updates WHERE created_at < datetime('now','-7 days')")
        if not db.execute("INSERT OR IGNORE INTO telegram_updates VALUES (?,datetime('now'))",(update_id,)).rowcount:
            return {"ok":True,"duplicate":True}
    bot=telegram_bot.Bot(token,allowed)
    try:
        bot.handle(update)
    except Exception as exc:
        log.warning("Telegram webhook failed: %s",type(exc).__name__)
        with storage.connection() as db:
            db.execute("DELETE FROM telegram_updates WHERE update_id=?",(update_id,))
        raise HTTPException(502,"Telegram update failed.")
    finally:
        bot.http.close()
    return {"ok":True}

@app.post("/api/reference-prices/preview")
def preview_price_audit(data: prices.PricePreview):
    from .demo import sample
    if data.demo_id not in SAMPLES:
        raise HTTPException(404,"Демо-документ не знайдено.")
    return prices.price_audit(sample(data.demo_id),[r.model_dump(mode="json") for r in data.rows])


@app.get("/api/contract-demo")
def contract_demo():
    return {"text":contracts.DEMO_TEXT}

@app.post("/api/audit-contract")
def audit_contract(data: contracts.ContractRequest, x_app_token: str | None = Header(None)):
    authorize(data.mode,x_app_token)
    if data.mode=="demo":
        if data.filename or data.file_base64 or data.text not in (None,contracts.DEMO_TEXT):
            raise HTTPException(400,"У DEMO доступний лише готовий приклад.")
        return contracts.response(contracts.DEMO_REPORT,demo=True)
    if not live_slots.acquire(blocking=False):
        raise HTTPException(429,"AI зайнятий.")
    try:
        try:
            source=contracts.source_text(data)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        try:
            return contracts.response(contracts.audit_live(source))
        except Exception as exc:
            log.warning("Contract audit failed: %s",type(exc).__name__)
            raise HTTPException(502,"Не вдалося отримати звіт із підтвердженими цитатами.") from exc
    finally:
        live_slots.release()

@app.post("/api/decision")
def decide(data: approvals.Decision, x_app_token: str | None = Header(None)):
    authorize(data.mode,x_app_token)
    try:
        return approvals.apply(data)
    except LookupError as exc:
        raise HTTPException(404,str(exc)) from exc
    except workspace.WorkspaceError as exc:
        raise HTTPException(409,str(exc)) from exc

@app.get("/api/complaint/{id}")
def complaint_draft(id: str, mode: Mode = "demo", x_app_token: str | None = Header(None)):
    authorize(mode,x_app_token)
    doc=storage.get(id,mode)
    if not doc:
        raise HTTPException(404,"Документ не знайдено.")
    if mode=="live" and workspace.snapshot(mode)["stages"].get(id)!="rejected":
        raise HTTPException(409,"Спочатку відхиліть документ.")
    return {"text":approvals.complaint(doc)}
