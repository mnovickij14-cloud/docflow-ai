"""Internal payment-review decisions and factual, unsent supplier drafts."""
from typing import Literal
from pydantic import Field
from .models import StrictModel
from . import storage, workspace

class Decision(StrictModel):
    mode: Literal["demo","live"]="live"
    doc_id: str=Field(min_length=1,max_length=100)
    decision: Literal["approve","reject"]

FINAL={"payment_approved","rejected"}

def complaint(doc):
    warnings=doc.get("audit_warnings",[])
    lines=[f"Тема: Уточнення документа № {doc.get('doc_number') or 'без номера'}",
           "Добрий день!",f"Просимо перевірити документ {doc.get('doc_type') or ''} № {doc.get('doc_number') or 'без номера'} від {doc.get('doc_date') or 'невідомої дати'} ({doc.get('vendor_name') or 'контрагент не визначений'}).",
           f"Заявлена сума: {doc.get('total_amount') or '—'} {doc.get('currency') or ''}."]
    if warnings:
        lines+=["Під час попередньої перевірки виявлено такі питання:"]+["• "+w for w in warnings]
        lines+=["Просимо звірити реквізити, суми та умови й надати пояснення або виправлений документ."]
    else:
        lines+=["Документ не погоджено під час внутрішньої перевірки. Просимо уточнити умови перед повторним розглядом."]
    lines+=["До завершення звірки просимо не вважати цей документ погодженим.",
            "З повагою,","[Ім’я / компанія]"]
    return "\n\n".join(lines)

def target_stage(doc, decision):
    if decision=="approve":
        if doc["doc_type"] not in ("Рахунок","Накладна"):
            raise workspace.WorkspaceError("Погодження оплати доступне лише для рахунків та накладних.")
        if doc.get("audit_warnings"):
            raise workspace.WorkspaceError("Погодження заблоковано: спочатку отримайте виправлений документ без зауважень.")
        return "payment_approved"
    return "rejected"

def apply(data, source="WEB"):
    doc=storage.get(data.doc_id,data.mode)
    if not doc:
        raise LookupError("Документ не знайдено.")
    target=target_stage(doc,data.decision)
    if data.mode=="demo":
        return {"stage":target,"complaint":complaint(doc) if target=="rejected" else None,"simulated":True}
    with storage.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT stage FROM workflow WHERE doc_id=?",(data.doc_id,)).fetchone()
        old=row["stage"] if row else "new"
        if old in FINAL and old!=target:
            raise workspace.WorkspaceError("Рішення вже зафіксовано. Створіть новий документ для повторного розгляду.")
        if old!=target:
            db.execute("INSERT INTO workflow VALUES (?,?,?) ON CONFLICT(doc_id) DO UPDATE SET stage=excluded.stage,updated_at=excluded.updated_at",
                       (data.doc_id,target,workspace.now()))
            workspace.append_activity(db,data.doc_id,"decision",f"{workspace.STAGES[old]} → {workspace.STAGES[target]} · {source}")
    return {"stage":target,"complaint":complaint(doc) if target=="rejected" else None,"simulated":False}
