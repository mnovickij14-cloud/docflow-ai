import base64
import io
from decimal import Decimal
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfWriter
from backend.main import app
from backend.demo import sample, sample_text
from backend.models import audit
from backend import analyzer, storage
from backend.compare import compare
from backend.export import excel

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("APP_TOKEN", raising=False)
    with TestClient(app) as c:
        yield c

def test_error_500():
    doc = sample("df-003")
    warnings = audit(doc)
    assert len(warnings) == 1
    assert "500.00 UAH" in warnings[0]
    assert doc.items[1].total == Decimal(5300)

@pytest.mark.parametrize("id", ["df-001","df-002"])
def test_correct(id):
    assert audit(sample(id)) == []

def test_grand_total():
    doc = sample("df-001")
    doc.total_amount += Decimal("10")
    assert "10.00" in audit(doc)[0]

def test_missing():
    doc = sample("df-001")
    doc.doc_date = None
    doc.items[0].price = None
    assert "Відсутня дата" in audit(doc)[0]
    assert any("неповні" in w for w in audit(doc))

def test_seed_idempotent(api):
    assert len(api.get("/api/documents").json()) == 3
    storage.init()
    assert len(api.get("/api/documents").json()) == 3

def test_demo_process(api, monkeypatch):
    def forbidden(*a, **k): pytest.fail("Demo called AI")
    monkeypatch.setattr(analyzer, "extract", forbidden)
    for id in ["df-001","df-002","df-003"]:
        r = api.post("/api/process", json={"demo_id":id})
        assert r.status_code == 200
        assert r.json()["id"] == id
    assert api.post("/api/process",json={"text":sample_text("df-001")}).status_code == 200
    assert api.post("/api/process",json={"text":"unknown"}).status_code == 400

def test_compare(api):
    r = api.post("/api/compare", json={"ids":["df-001","df-002","df-003"]})
    assert r.status_code == 200
    assert r.json()["recommended_id"] == "df-002"
    assert r.json()["comparable"]
    assert r.json()["ai_analysis"] is None

@pytest.mark.parametrize("ids,status",[([],422),(["df-001","df-001"],400),(["df-001","absent"],404)])
def test_compare_validation(api,ids,status):
    assert api.post("/api/compare",json={"ids":ids}).status_code==status

def test_different_currency(api):
    docs=storage.list_docs("demo")[:2]
    docs[1]["currency"]="USD"
    assert compare(docs)["recommended_id"] is None

def test_different_quantity(api):
    docs=storage.list_docs("demo")[:2]
    docs[1]["items"][0]["quantity"]="33"
    assert compare(docs)["comparable"] is False

def test_excel(api):
    r=api.get("/api/export/excel")
    assert r.status_code==200
    wb=load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames==["Документи","Позиції","Аудит"]
    assert wb["Документи"].max_row==4
    assert wb["Позиції"].max_row==10
    assert wb["Документи"]["F2"].data_type=="n"
    assert any("500.00" in str(row[3]) for row in wb["Аудит"].values)

def test_excel_formula_injection(api):
    docs=storage.list_docs("demo")
    docs[0]["vendor_name"]='=HYPERLINK("https://example.com","click")'
    wb=load_workbook(io.BytesIO(excel(docs)))
    assert wb["Документи"]["C2"].data_type=="s"

def test_webhook(api):
    for id,status in [("df-001",200),("df-003",422)]:
        r=api.post("/api/webhook/"+id).json()
        assert r["simulated"] and r["status_code"]==status
        assert r["payload"]["document"]["id"]==id

def test_live_disabled(api):
    assert api.get("/api/documents?mode=live").status_code==503

def test_live_auth_and_separation(api,monkeypatch):
    monkeypatch.setenv("APP_TOKEN","test-only-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-only-key")
    assert api.get("/api/documents?mode=live").status_code==401
    headers={"X-App-Token":"test-only-token"}
    called=[]
    def fake(*args):
        called.append(args)
        return sample("df-001")
    monkeypatch.setattr(analyzer,"extract",fake)
    assert api.get("/api/documents?mode=live",headers=headers).json()==[]
    for _ in range(2):
        resp=api.post("/api/process",headers=headers,json={"mode":"live","text":"invoice"})
        assert resp.status_code==200
        assert resp.json()["mode"]=="live"
    assert len(called)==1
    assert len(api.get("/api/documents").json())==3
    assert len(api.get("/api/documents?mode=live",headers=headers).json())==1
    assert api.get("/api/export/excel?mode=live").status_code==401

def test_pdf():
    writer=PdfWriter()
    writer.add_blank_page(width=100,height=100)
    stream=io.BytesIO()
    writer.write(stream)
    blocks=analyzer.file_blocks("test.pdf",base64.b64encode(stream.getvalue()).decode())
    assert blocks[0]["type"]=="document"

@pytest.mark.parametrize("name,raw",[("bad.pdf",b"bad"),("bad.png",b"bad"),("bad.exe",b"abc")])
def test_bad_file(name,raw):
    with pytest.raises(ValueError):
        analyzer.file_blocks(name,base64.b64encode(raw).decode())

@pytest.mark.parametrize("name,raw,media",[("a.png",b"\x89PNG\r\n\x1a\n"+"sample".encode(),"image/png"),("a.jpeg",b"\xff\xd8\xffabc","image/jpeg"),("a.webp",b"RIFF0000WEBP","image/webp")])
def test_vision_blocks(name,raw,media):
    assert analyzer.file_blocks(name,base64.b64encode(raw).decode())[0]["source"]["media_type"]==media

def test_structured_vision_extraction(monkeypatch):
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use",name="extract_document",input=sample("df-003").model_dump(mode="json"))])
    monkeypatch.setattr(analyzer,"client",lambda:SimpleNamespace(messages=SimpleNamespace(create=create)))
    doc=analyzer.extract(None,"a.png",base64.b64encode(b"\x89PNG\r\n\x1a\nabc").decode())
    assert audit(doc) and calls[0]["messages"][0]["content"][0]["type"]=="image"
    assert calls[0]["tool_choice"]["name"]=="extract_document"

def test_health_and_home(api):
    assert api.get("/api/health").json()["ok"]
    assert "DocFlow AI" in api.get("/").text

def test_oversized_body(api):
    assert api.post("/api/process",content=b"x"*7_400_000).status_code==413

def test_audit_warnings_include_math(api):
    d=api.post("/api/process",json={"demo_id":"df-003"}).json()
    assert any("500.00" in w for w in d["audit_warnings"])
    assert len(d["audit_warnings"])==2

def test_demo_mismatched_text(api):
    assert api.post("/api/process",json={"demo_id":"df-001","text":"unrelated"}).status_code==400

def test_live_compare_mock(api,monkeypatch):
    monkeypatch.setenv("APP_TOKEN","test-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-key")
    storage.save("a",sample("df-001"),"test")
    storage.save("b",sample("df-002"),"test")
    def simulated(data):
        assert len(data["rows"][0]["items"]) == 3
        return "Тестовий AI-аналіз"
    monkeypatch.setattr(analyzer,"compare_with_ai",simulated)
    r=api.post("/api/compare",headers={"X-App-Token":"test-token"},json={"mode":"live","ids":["a","b"]})
    assert r.status_code==200 and r.json()["ai_analysis"]=="Тестовий AI-аналіз"

def test_live_compare_fallback(api,monkeypatch):
    monkeypatch.setenv("APP_TOKEN","test-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-key")
    storage.save("a",sample("df-001"),"test")
    storage.save("b",sample("df-002"),"test")
    def fail(data): raise RuntimeError("Unavailable")
    monkeypatch.setattr(analyzer,"compare_with_ai",fail)
    r=api.post("/api/compare",headers={"X-App-Token":"test-token"},json={"mode":"live","ids":["a","b"]})
    assert r.status_code==200 and r.json()["ai_warning"]

def test_no_sensitive_validation_echo(api):
    r=api.post("/api/process",json={"mode":"unknown","text":"private-document"})
    assert r.status_code==422 and "private-document" not in r.text

def test_workspace_demo_is_readonly(api):
    w = api.get("/api/workspace").json()
    assert w["stages"]["df-003"] == "new"
    assert len(w["tasks"]) == 2
    assert api.post("/api/workspace/action", json={"mode":"demo","action":"stage","doc_id":"df-003","stage":"approved"}).status_code == 400
    assert api.get("/api/workspace").json()["stages"]["df-003"] == "new"


def test_workspace_live_workflow(api, monkeypatch):
    monkeypatch.setenv("APP_TOKEN","test-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-key")
    headers = {"X-App-Token":"test-token"}
    storage.save("live-a",sample("df-003"),"test")
    def action(**kwargs):
        return api.post("/api/workspace/action",headers=headers,json={"mode":"live","doc_id":"live-a",**kwargs})
    assert api.get("/api/workspace?mode=live").status_code == 401
    assert action(action="stage",stage="review").json()["stages"]["live-a"] == "review"
    assert action(action="note",text="Перевірити рахунок").status_code == 200
    result = action(action="task_create",text="Уточнити ціну",due_date="2026-12-22").json()
    task = result["tasks"][0]
    assert task["done"] is False
    assert action(action="task_toggle",task_id=task["id"],done=True).json()["tasks"][0]["done"] is True
    storage.init()
    snapshot = api.get("/api/workspace?mode=live",headers=headers).json()
    assert snapshot["stages"]["live-a"] == "review"
    assert snapshot["tasks"][0]["done"] is True
    assert any(a["text"] == "Перевірити рахунок" for a in snapshot["activity"])
    assert "live-a" not in api.get("/api/workspace").json()["stages"]
    assert storage.get("live-a","live")["total_amount"] == "9700"
    assert api.post("/api/workspace/action",headers=headers,json={"mode":"live","doc_id":"df-003","action":"stage","stage":"review"}).status_code == 404


def test_workspace_invalid_actions(api,monkeypatch):
    monkeypatch.setenv("APP_TOKEN","test-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-key")
    h={"X-App-Token":"test-token"}
    storage.save("one",sample("df-001"),"test")
    storage.save("two",sample("df-002"),"test")
    def act(doc_id,**fields):
        return api.post("/api/workspace/action",headers=h,json={"mode":"live","doc_id":doc_id,**fields})
    assert act("one",action="stage",stage="paid").status_code==422
    assert act("one",action="note",text=" ").status_code==422
    assert act("one",action="task_create",text="test").status_code==422
    task=act("one",action="task_create",text="test",due_date="2026-12-22").json()["tasks"][0]
    assert act("two",action="task_toggle",task_id=task["id"],done=True).status_code==404
    assert api.post("/api/workspace/action",json={"mode":"live","doc_id":"one","action":"note","text":"test"}).status_code==401
