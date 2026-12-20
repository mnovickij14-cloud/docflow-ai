import base64
import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from backend import approvals, contracts, storage, telegram_bot, workspace
from backend.demo import sample
from backend.main import app

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH",str(tmp_path/"test.db"))
    monkeypatch.setenv("ANTHROPIC_API_KEY","test")
    monkeypatch.setenv("APP_TOKEN","test-app")
    monkeypatch.setenv("TELEGRAM_AUTO_WEBHOOK","0")
    with TestClient(app) as c:
        yield c

HEAD={"X-App-Token":"test-app"}

def test_demo_contract_three_grounded_risks(api,monkeypatch):
    monkeypatch.setattr(contracts.analyzer,"client",lambda:pytest.fail("DEMO must not call AI"))
    doc=api.get("/api/contract-demo").json()["text"]
    r=api.post("/api/audit-contract",json={"mode":"demo","text":doc}).json()
    assert len(r["risks"])==3 and all(x["quote"] in doc for x in r["risks"])
    assert api.post("/api/audit-contract",json={"mode":"demo","text":"other"}).status_code==400

def test_live_contract_quote_verification(api,monkeypatch):
    report=contracts.DEMO_REPORT
    class Fake:
        def create(self,**kwargs):
            assert kwargs["messages"][0]["content"]==contracts.DEMO_TEXT
            return SimpleNamespace(content=[SimpleNamespace(type="tool_use",name="contract_screening",input=report.model_dump())])
    monkeypatch.setattr(contracts.analyzer,"client",lambda:SimpleNamespace(messages=Fake()))
    body={"mode":"live","text":contracts.DEMO_TEXT}
    assert api.post("/api/audit-contract",json=body).status_code==401
    assert api.post("/api/audit-contract",json=body,headers=HEAD).json()["mode"]=="live"
    report=report.model_copy(update={"risks":[report.risks[0].model_copy(update={"quote":"Вигаданий текст"})]})
    assert api.post("/api/audit-contract",json=body,headers=HEAD).status_code==502

def test_missing_clause_has_no_fabricated_quote():
    r=contracts.Risk(title="Строк",severity="Medium",quote=None,missing_clause=True,explanation="Не знайдено",replacement="Погодити строк")
    assert contracts.verify(contracts.ContractReport(summary="Ризик",risks=[r]),"Договір")
    with pytest.raises(ValueError):
        contracts.verify(contracts.ContractReport(summary="Ризик",risks=[r.model_copy(update={"quote":"Договір"})]),"Договір")

def test_pdf_validation_and_extracted_source(api,monkeypatch):
    body={"mode":"live","filename":"contract.pdf","file_base64":"YWJj"}
    assert api.post("/api/audit-contract",json=body,headers=HEAD).status_code==422
    writer=PdfWriter(); writer.add_blank_page(100,100); buf=io.BytesIO();writer.write(buf)
    body["file_base64"]=base64.b64encode(buf.getvalue()).decode()
    assert api.post("/api/audit-contract",json=body,headers=HEAD).status_code==422
    monkeypatch.setattr(contracts.analyzer,"file_blocks",lambda *a:[{},{"text":"Локальний текст:\n"+contracts.DEMO_TEXT}])
    assert contracts.source_text(contracts.ContractRequest(**body))==contracts.DEMO_TEXT

def test_reject_and_complaint_demo_is_readonly(api):
    r=api.post("/api/decision",json={"mode":"demo","doc_id":"df-003","decision":"reject"}).json()
    assert r["stage"]=="rejected" and "500.00 UAH" in r["complaint"]
    assert api.get("/api/workspace").json()["stages"]["df-003"]=="new"
    assert api.post("/api/decision",json={"mode":"demo","doc_id":"df-003","decision":"approve"}).status_code==409

def test_final_decision_live_idempotent_and_webhook_block(api):
    storage.save("flagged",sample("df-003"),"test")
    body={"doc_id":"flagged","decision":"reject"}
    assert api.post("/api/decision",json=body).status_code==401
    assert api.post("/api/decision",json=body,headers=HEAD).json()["stage"]=="rejected"
    assert api.post("/api/decision",json=body,headers=HEAD).status_code==200
    snap=api.get("/api/workspace?mode=live",headers=HEAD).json()
    assert snap["stages"]["flagged"]=="rejected"
    assert len([a for a in snap["activity"] if a["kind"]=="decision"])==1
    assert api.post("/api/workspace/action",json={"doc_id":"flagged","action":"stage","stage":"review"},headers=HEAD).status_code==400
    assert api.post("/api/webhook/flagged?mode=live",headers=HEAD).status_code==409
    draft=api.get("/api/complaint/flagged?mode=live",headers=HEAD).json()["text"]
    assert "500.00 UAH" in draft and "РН-2026-112" in draft

def test_clean_invoice_approval_and_conflict(api):
    d=sample("df-001").model_copy(update={"doc_type":"Рахунок"})
    storage.save("clean",d,"test")
    r=api.post("/api/decision",json={"doc_id":"clean","decision":"approve"},headers=HEAD)
    assert r.status_code==200 and r.json()["stage"]=="payment_approved"
    assert api.post("/api/decision",json={"doc_id":"clean","decision":"reject"},headers=HEAD).status_code==409
    assert api.get("/api/complaint/clean?mode=live",headers=HEAD).status_code==409
    assert api.post("/api/workspace/action",json={"doc_id":"clean","action":"stage","stage":"payment_approved"},headers=HEAD).status_code==422

def test_telegram_buttons_and_callback_allowlist(api,monkeypatch):
    doc_id="live-"+"a"*64
    d=storage.save(doc_id,sample("df-003"),"test")
    keyboard=telegram_bot.approval_keyboard(doc_id)
    buttons=keyboard["inline_keyboard"][0]
    assert all(len(x["callback_data"].encode())<=64 for x in buttons)
    bot=telegram_bot.Bot("fake",["123"],ingest=lambda *a,**k:d)
    calls=[]
    monkeypatch.setattr(bot,"call",lambda meth,**kw:calls.append((meth,kw)))
    bot.handle({"message":{"chat":{"id":123,"type":"private"},"text":"test"}})
    assert calls[-1][1]["reply_markup"]==keyboard
    cb={"callback_query":{"id":"cb","from":{"id":999},"message":{"chat":{"id":123,"type":"private"},"message_id":5},"data":buttons[1]["callback_data"]}}
    assert bot.handle(cb) is None
    cb["callback_query"]["from"]["id"]=123
    cb["callback_query"]["data"]=buttons[0]["callback_data"]
    bot.handle(cb)
    assert calls[-1][1]["show_alert"]
    cb["callback_query"]["data"]=buttons[1]["callback_data"]
    bot.handle(cb)
    assert workspace.snapshot("live")["stages"][doc_id]=="rejected"
    assert any("500.00 UAH" in kw.get("text","") for m,kw in calls if m=="sendMessage")
    bot.http.close()

def test_webhook_callbacks_are_authorized_and_deduplicated(api,monkeypatch):
    for k,v in {"TELEGRAM_BOT_TOKEN":"test","TELEGRAM_WEBHOOK_SECRET":"secret","TELEGRAM_ALLOWED_CHAT_IDS":"123"}.items():monkeypatch.setenv(k,v)
    calls=[]
    monkeypatch.setattr(telegram_bot.Bot,"handle",lambda self,u:calls.append(u))
    body={"update_id":88,"callback_query":{"id":"cb","from":{"id":999},"message":{"chat":{"id":123,"type":"private"}},"data":"df:r:fake"}}
    h={"X-Telegram-Bot-Api-Secret-Token":"secret"}
    assert api.post("/api/telegram/webhook",json=body,headers=h).status_code==200 and not calls
    body["callback_query"]["from"]["id"]=123
    assert api.post("/api/telegram/webhook",json=body,headers=h).json()=={"ok":True}
    assert api.post("/api/telegram/webhook",json=body,headers=h).json()["duplicate"]
    assert len(calls)==1

def test_render_registers_callback_updates(monkeypatch):
    for k,v in {"TELEGRAM_AUTO_WEBHOOK":"1","TELEGRAM_BOT_TOKEN":"fake","TELEGRAM_WEBHOOK_SECRET":"s"*32,"TELEGRAM_ALLOWED_CHAT_IDS":"123","ANTHROPIC_API_KEY":"fake","APP_TOKEN":"fake","RENDER_EXTERNAL_URL":"https://docflow-example.onrender.com"}.items():monkeypatch.setenv(k,v)
    calls=[]
    monkeypatch.setattr(telegram_bot.Bot,"call",lambda self,method,**params: calls.append((method,params)) or ({"url":""} if method=="getWebhookInfo" else True))
    assert telegram_bot.configure_render_webhook(True)
    assert calls[-1][1]["allowed_updates"]==["message","callback_query"]
