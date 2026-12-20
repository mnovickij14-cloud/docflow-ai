from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

DocType = Literal["Рахунок", "Накладна", "Комерційна пропозиція", "Заявка з чату", "Договір"]
Amount = Decimal
CENT = Decimal("0.01")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Item(StrictModel):
    name: str = Field(min_length=1, max_length=300)
    quantity: Decimal | None = Field(ge=0, le=10**9)
    unit: str = Field(max_length=40)
    price: Decimal | None = Field(ge=0, le=10**12)
    total: Decimal | None = Field(ge=0, le=10**15)


class Document(StrictModel):
    doc_type: DocType
    vendor_name: str | None = Field(max_length=250)
    doc_number: str | None = Field(max_length=100)
    doc_date: date | None
    items: list[Item] = Field(max_length=250)
    total_amount: Decimal | None = Field(ge=0, le=10**15)
    currency: str | None = Field(pattern=r"^[A-Z]{3}$")
    terms: str = Field(default="", max_length=2000)
    audit_warnings: list[str] = Field(default_factory=list, max_length=100)


class ProcessRequest(StrictModel):
    mode: Literal["demo", "live"] = "demo"
    text: str | None = Field(default=None, max_length=100000)
    filename: str | None = Field(default=None, max_length=200)
    file_base64: str | None = Field(default=None, max_length=7_000_000)
    demo_id: str | None = None


class Selection(StrictModel):
    mode: Literal["demo", "live"] = "demo"
    ids: list[str] = Field(min_length=2, max_length=3)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def audit(doc: Document) -> list[str]:
    """Independent arithmetic audit; do not silently change source amounts."""
    warnings = []
    if not doc.doc_date:
        warnings.append("Відсутня дата документа.")
    if not doc.doc_number:
        warnings.append("Відсутній номер документа.")
    if not doc.vendor_name:
        warnings.append("Не визначено контрагента.")
    if not doc.currency:
        warnings.append("Не визначено валюту.")
    if not doc.items:
        warnings.append("Немає розпізнаних позицій.")
    for i, item in enumerate(doc.items, 1):
        if None in (item.quantity, item.price, item.total):
            warnings.append(f"Позиція {i}: неповні числові дані.")
            continue
        expected = money(item.quantity * item.price)
        delta = money(item.total) - expected
        if delta:
            warnings.append(f"Позиція {i} «{item.name}»: очікується {expected:.2f}, вказано {item.total:.2f}; розбіжність {abs(delta):.2f} {doc.currency or ''}.")
    if doc.total_amount is None:
        warnings.append("Не визначена загальна сума.")
    elif doc.items and all(i.total is not None for i in doc.items):
        subtotal = sum((money(i.total) for i in doc.items), Decimal(0))
        delta = money(doc.total_amount) - subtotal
        if delta:
            warnings.append(f"Підсумок не збігається із сумою рядків: розбіжність {abs(delta):.2f} {doc.currency or ''}. Перевірте ПДВ, знижки й доставку.")
    return warnings
