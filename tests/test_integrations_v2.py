import base64
import io
import json
from decimal import Decimal
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from backend import prices, storage, analyzer, webhook
from backend.demo import sample
from backend.main import app
from backend.telegram_bot import Bot, report

@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setenv("DATABASE_PATH",str(tmp_path/"test.sqlite"))
    monkeypatch.setenv("APP_TOKEN","test-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-key")
    monkeypatch.delenv("WEBHOOK_URL",raising=False)
    monkeypatch.delenv("WEBHOOK_SECRET",raising=False)
    with TestClient(app) as c:
        yield c

H={"X-App-Token":"test-token"}

def row(name="Тонер картридж",price="1100",vendor="ТОВ «Нова Комплектація»",unit="шт",currency="UAH"):
    return {"name":name,"price":price,"vendor":vendor,"unit":unit,"currency":currency}

def test_fuzzy_and_precise_overpayment():
    d=sample("df-003")
    result=prices.price_audit(d,[row("Тонер картрідж","1099.95")])
    assert result["rows"][1]["status"]=="fuzzy"
    assert result["matched"]==1 and result["unmatched"]==2
    assert Decimal(result["overpayment"])==Decimal("400.20")
    assert "400.20 UAH" in result["warnings"][-1]
    assert prices.math_amount(d)=="500.00"

@pytest.mark.parametrize("reference",[row(unit="пач"),row(currency="USD"),row(vendor="ТОВ Інший"),row(name="Тонер картридж 123"),row(unit="")])
def test_wrong_reference_never_flags(reference):
    assert prices.price_audit(sample("df-003"),[reference])["overpayment"]=="0.00"

def test_ambiguous_matches_and_numeric_guard():
    assert prices.match_price("Картридж 123",[row(name="Картридж 124")])[1]=="unmatched"
    assert prices.match_price("Тонер картридж",[row(name="Тонер картридж"),row(name="Тонер картридж")])[1]=="ambiguous"

def test_reference_prices_import_and_demo(api):
    assert len(api.get("/api/reference-prices").json())==10
    csv="name;price;currency;vendor;unit\nТонер картридж;1100,25;UAH;ТОВ «Нова Комплектація»;шт\n"
    encoded=base64.b64encode(csv.encode()).decode()
    body={"mode":"demo","filename":"prices.csv","file_base64":encoded}
    r=api.post("/api/reference-prices/import",json=body)
    assert r.json()["preview"][0]["price"]=="1100.25"
    assert len(api.get("/api/reference-prices").json())==10
    assert api.post("/api/reference-prices",json={"mode":"demo","rows":[row()]}).status_code==400
    assert api.post("/api/reference-prices/import",json={**body,"mode":"live"}).status_code==401
    assert api.post("/api/reference-prices/import",headers=H,json={**body,"mode":"live"}).json()["imported"]==1
    assert len(api.get("/api/reference-prices?mode=live",headers=H).json())==1

def test_excel_import():
    wb=Workbook()
    wb.active.append(["назва товару","ціна","валюта","постачальник","од."])
    wb.active.append(["Тонер картридж",1100.25,"UAH","ТОВ Приклад","шт"])
    f=io.BytesIO();wb.save(f)
    r=prices.parse_file("reference.xlsx",base64.b64encode(f.getvalue()).decode())
    assert r[0].price==Decimal("1100.25")

def test_excel_formula_rejected():
    wb=Workbook();wb.active.append(["name","price","currency","vendor","unit"])
    wb.active.append(["Товар","=100+2","UAH","ТОВ Приклад","шт"])
    f=io.BytesIO();wb.save(f)
    with pytest.raises(ValueError):
        prices.parse_file("bad.xlsx",base64.b64encode(f.getvalue()).decode())

def test_processing_snapshot_kpis_and_isolation(api,monkeypatch):
    monkeypatch.setattr(analyzer,"extract",lambda *a:sample("df-003"))
    assert api.post("/api/reference-prices",headers=H,json={"rows":[row()]}).status_code==200
    result=api.post("/api/process",headers=H,json={"mode":"live","text":"рахунок 1"}).json()
    assert result["price_audit"]["overpayment"]=="400.00"
    assert any("КРИТИЧНО" in w for w in result["audit_warnings"])
    assert result["total_amount"]=="9700"
    assert api.post("/api/reference-prices",headers=H,json={"rows":[row(price="1200")]}).status_code==200
    persisted=api.get("/api/documents?mode=live",headers=H).json()[0]
    assert persisted["price_audit"]["overpayment"]=="400.00"
    kpi=api.get("/api/analytics?mode=live",headers=H).json()
    assert kpi=={"count":1,"currencies":{"UAH":{"math":"500.00","price":"400.00"}}}
    assert api.get("/api/analytics").json()["currencies"]["UAH"]["math"]=="500.00"
    assert api.get("/api/analytics?mode=live").status_code==401

def test_demo_preview(api):
    r=api.post("/api/reference-prices/preview",json={"rows":[row()]}).json()
    assert r["overpayment"]=="400.00"
    assert api.get("/api/analytics").json()["currencies"]["UAH"]["price"]=="0.00"

def test_webhook_payload_and_live_post(api,monkeypatch):
    doc=storage.save("clean",sample("df-001"),"test")
    body=webhook.payload(doc)
    assert body["event"]=="document.processed"
    assert body["sheets_row"][:4]==["clean","2026-12-18","КП-2026-041","ТОВ «Офіс Партнер»"]
    monkeypatch.setenv("WEBHOOK_URL","https://hooks.example.com/path")
    monkeypatch.setenv("WEBHOOK_SECRET","test-secret")
    monkeypatch.setattr(webhook.socket,"getaddrinfo",lambda *a,**k:[(None,None,None,None,("93.184.216.34",443))])
    requests=[]
    def handler(req):
        requests.append(req);return httpx.Response(200,json={"ok":True})
    result=webhook.deliver(doc,"live",client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert result["sent"] and not result["simulated"]
    assert requests[0].headers["Idempotency-Key"]=="clean"
    assert json.loads(requests[0].content)["webhook_secret"]=="test-secret"
    assert "webhook_secret" not in result["payload"]
    assert webhook.deliver(doc,"demo")["simulated"]

def test_google_redirect_and_secret_not_forwarded(api,monkeypatch):
    doc=storage.save("clean",sample("df-001"),"test")
    monkeypatch.setenv("WEBHOOK_URL","https://script.google.com/macros/s/id/exec")
    monkeypatch.setenv("WEBHOOK_SECRET","test-secret")
    monkeypatch.setattr(webhook.socket,"getaddrinfo",lambda *a,**k:[(None,None,None,None,("93.184.216.34",443))])
    def handler(req):
        if req.method=="POST":return httpx.Response(302,headers={"location":"https://script.googleusercontent.com/macros/echo?id=123"})
        assert "x-docflow-secret" not in req.headers
        return httpx.Response(200,json={"ok":True})
    assert webhook.deliver(doc,"live",client=httpx.Client(transport=httpx.MockTransport(handler)))["sent"]

def test_private_webhook_blocked(monkeypatch):
    monkeypatch.setattr(webhook.socket,"getaddrinfo",lambda *a,**k:[(None,None,None,None,("127.0.0.1",443))])
    with pytest.raises(ValueError):webhook.checked_url("https://example.com/private")

def test_warning_blocks_live_webhook(api,monkeypatch):
    storage.save("bad",sample("df-003"),"test")
    monkeypatch.setenv("WEBHOOK_URL","https://example.com/hook")
    r=api.post("/api/webhook/bad?mode=live",headers=H).json()
    assert r["status_code"]==422 and not r["sent"]

def update(**data):
    return {"update_id":1,"message":{"chat":{"id":123,"type":"private"},**data}}

@pytest.mark.parametrize("message,filename,text",[
    ({"text":"Замовлення 1"},None,"Замовлення 1"),
    ({"photo":[{"file_id":"small"},{"file_id":"big","file_size":50}]},"telegram-photo.jpg",None),
    ({"document":{"file_id":"pdf","file_name":"invoice.pdf"}},"invoice.pdf",None),
    ({"voice":{"file_id":"voice"}} ,None,"Голосова заявка"),
])
def test_telegram_handling(api,monkeypatch,message,filename,text):
    received=[]
    def ingest(data,source):
        received.append((data,source))
        return storage.save("telegram-test",sample("df-003"),source)
    bot=Bot("fake-token",["123"],ingest=ingest,transcribe=lambda raw:"Голосова заявка")
    monkeypatch.setattr(bot,"download",lambda attachment:b"fake file")
    replies=[]
    monkeypatch.setattr(bot,"reply",lambda chat,msg:replies.append((chat,msg)))
    bot.handle(update(**message))
    assert received[0][0].filename==filename and received[0][0].text==text
    assert "Telegram" in received[0][1]
    assert "500" in replies[0][1]
    assert storage.get("telegram-test","live")
    bot.http.close()

def test_telegram_rejects_other_chats(monkeypatch):
    bot=Bot("fake-token",["124"],ingest=lambda *a:pytest.fail("Unauthorized ingestion"))
    assert bot.handle(update(text="private")) is None
    bot.http.close()

def test_telegram_file_limit(monkeypatch):
    bot=Bot("fake-token",["123"],ingest=lambda *a:pytest.fail("Oversized"))
    with pytest.raises(ValueError):bot.download({"file_id":"large","file_size":6*1024*1024})
    bot.http.close()


def test_separate_crm_and_sheets_destinations(api,monkeypatch):
    import hashlib, hmac
    doc=storage.save('clean-two',sample('df-001'),'test')
    monkeypatch.setenv('CRM_WEBHOOK_URL','https://crm.example.com/import')
    monkeypatch.setenv('CRM_WEBHOOK_SECRET','crm-sign')
    monkeypatch.setenv('CRM_AUTH_HEADER','X-API-Key')
    monkeypatch.setenv('CRM_AUTH_VALUE','only-crm')
    monkeypatch.setenv('SHEETS_WEBHOOK_URL','https://script.google.com/macros/s/id/exec')
    monkeypatch.setenv('SHEETS_WEBHOOK_SECRET','only-sheets')
    monkeypatch.setattr(webhook.socket,'getaddrinfo',lambda *a,**k:[(None,None,None,None,('93.184.216.34',443))])
    calls=[]
    def handler(req):
        calls.append(req)
        if req.url.host=='crm.example.com':
            assert req.headers['X-API-Key']=='only-crm'
            assert req.headers['X-DocFlow-Signature']=='sha256='+hmac.new(b'crm-sign',req.content,hashlib.sha256).hexdigest()
            assert b'only-sheets' not in req.content and b'crm-sign' not in req.content
        else:
            assert json.loads(req.content)['webhook_secret']=='only-sheets'
            assert 'X-API-Key' not in req.headers
        return httpx.Response(200,json={'ok':True})
    for dest in ['crm','sheets']:
        assert webhook.deliver(doc,'live',client=httpx.Client(transport=httpx.MockTransport(handler)),destination=dest)['sent']
    assert [req.url.host for req in calls]==['crm.example.com','script.google.com']
    assert api.get('/api/integrations/status',headers=H).json()['destinations']=={'default':False,'sheets':False,'crm':False}
    assert api.get('/api/integrations/status?mode=live',headers=H).json()['destinations']['crm']


def test_crm_api_scoped_read(api,monkeypatch):
    monkeypatch.setenv('CRM_READ_TOKEN','crm-only')
    storage.save('crm-record',sample('df-001'),'test')
    assert api.get('/api/integration/documents').status_code==401
    assert api.get('/api/integration/documents',headers={'X-CRM-Token':'test-token'}).status_code==401
    result=api.get('/api/integration/documents',headers={'X-CRM-Token':'crm-only'}).json()
    assert [d['id'] for d in result['documents']]==['crm-record']
    assert api.get('/api/integration/documents/df-001',headers={'X-CRM-Token':'crm-only'}).status_code==404
    assert api.get('/api/documents?mode=live',headers={'X-App-Token':'crm-only'}).status_code==401


def test_telegram_webhook_auth_and_dedup(api,monkeypatch):
    from backend import telegram_bot
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN','test-bot')
    monkeypatch.setenv('TELEGRAM_WEBHOOK_SECRET','telegram-secret')
    monkeypatch.setenv('TELEGRAM_ALLOWED_CHAT_IDS','123')
    seen=[]
    monkeypatch.setattr(telegram_bot.Bot,'handle',lambda self, u:seen.append(u['update_id']))
    path='/api/telegram/webhook'; headers={'X-Telegram-Bot-Api-Secret-Token':'telegram-secret'}
    body=update(text='Тест')
    assert api.post(path,json=body).status_code==401
    assert api.post(path,json=body,headers=headers).json()=={'ok':True}
    assert api.post(path,json=body,headers=headers).json()['duplicate'] is True
    assert seen==[1]
    other=update(text='Тест');other['message']['chat']['id']=456
    assert api.post(path,json=other,headers=headers).status_code==200
    assert seen==[1]


@pytest.mark.parametrize('existing,expected',[
    ('',True),('https://docflow-example.onrender.com/api/telegram/webhook',True),
    ('https://other.example.com/incoming',False),
])
def test_render_webhook_registration(monkeypatch,existing,expected):
    from backend import telegram_bot
    for k,v in {'TELEGRAM_AUTO_WEBHOOK':'1','TELEGRAM_BOT_TOKEN':'fake',
                'TELEGRAM_WEBHOOK_SECRET':'s'*32,'TELEGRAM_ALLOWED_CHAT_IDS':'123',
                'ANTHROPIC_API_KEY':'fake','APP_TOKEN':'fake',
                'RENDER_EXTERNAL_URL':'https://docflow-example.onrender.com'}.items():
        monkeypatch.setenv(k,v)
    calls=[]
    def call(self,method,**params):
        calls.append((method,params))
        return {'url':existing} if method=='getWebhookInfo' else True
    monkeypatch.setattr(Bot,'call',call)
    assert telegram_bot.configure_render_webhook() is expected
    assert [m for m,p in calls]==(['getWebhookInfo','setWebhook'] if expected else ['getWebhookInfo'])
    if expected:
        assert calls[1][1]=={'url':'https://docflow-example.onrender.com/api/telegram/webhook',
                            'secret_token':'s'*32,'allowed_updates':['message']}
    monkeypatch.setenv('TELEGRAM_AUTO_WEBHOOK','0')
    assert not telegram_bot.configure_render_webhook()
