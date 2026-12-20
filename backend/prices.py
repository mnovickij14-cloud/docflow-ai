"""Approved reference prices and conservative deterministic matching."""
import base64
import csv
import io
import re
import unicodedata
import zipfile
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal
from openpyxl import load_workbook
from pydantic import Field, ValidationError, field_validator
from .models import StrictModel, Document, money

DEMO_PRICES = [
    ("Папір А4, 500 арк.", "пач", "170", "ТОВ «Нова Комплектація»"),
    ("Тонер картридж", "шт", "1200", "ТОВ «Нова Комплектація»"),
    ("Папка-реєстратор", "шт", "100", "ТОВ «Нова Комплектація»"),
    ("Ручка кулькова синя", "шт", "18.50", "ТОВ «Нова Комплектація»"),
    ("Стікери 76 × 76 мм", "пач", "65", "ТОВ «Нова Комплектація»"),
    ("Папір А4, 500 арк.", "пач", "180", "ТОВ «Офіс Партнер»"),
    ("Тонер картридж", "шт", "1250", "ТОВ «Офіс Партнер»"),
    ("Папка-реєстратор", "шт", "110", "ТОВ «Офіс Партнер»"),
    ("Папір А4, 500 арк.", "пач", "165", "ТОВ «Промо Саплай»"),
    ("Конверт C4", "шт", "9.50", "ТОВ «Промо Саплай»"),
]


def norm(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value or "").casefold(), flags=re.UNICODE))


def unit_key(value):
    key = norm(value)
    return {"штука":"шт","штук":"шт","пачка":"пач","пачок":"пач","упаковка":"уп"}.get(key,key)


class ReferencePrice(StrictModel):
    name: str = Field(min_length=1, max_length=300)
    price: Decimal = Field(ge=0, le=10**12, decimal_places=4)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    vendor: str = Field(min_length=1, max_length=250)
    unit: str = Field(default="", max_length=40)

    @field_validator("currency", mode="before")
    @classmethod
    def uppercase(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("name", "vendor")
    @classmethod
    def meaningful(cls, value):
        if not norm(value):
            raise ValueError("Empty normalized field")
        return value


class PriceRequest(StrictModel):
    mode: Literal["demo", "live"] = "live"
    rows: list[ReferencePrice] = Field(min_length=1, max_length=1000)


class PriceImport(StrictModel):
    mode: Literal["demo", "live"] = "live"
    filename: str = Field(max_length=200)
    file_base64: str = Field(max_length=7_000_000)


def init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS reference_prices (
        id INTEGER PRIMARY KEY, mode TEXT NOT NULL, name TEXT NOT NULL,
        name_key TEXT NOT NULL, price TEXT NOT NULL, currency TEXT NOT NULL,
        vendor TEXT NOT NULL, vendor_key TEXT NOT NULL, unit TEXT NOT NULL,
        unit_key TEXT NOT NULL, UNIQUE(mode, name_key, currency, vendor_key, unit_key)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS document_price_audits (
        doc_id TEXT PRIMARY KEY, result TEXT NOT NULL
    )""")
    for name, unit, price, vendor in DEMO_PRICES:
        db.execute("""INSERT OR IGNORE INTO reference_prices
            (mode,name,name_key,price,currency,vendor,vendor_key,unit,unit_key)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            ("demo",name,norm(name),price,"UAH",vendor,norm(vendor),unit,unit_key(unit)))


def get_prices(db, mode):
    return [dict(r) for r in db.execute(
        "SELECT id,name,price,currency,vendor,unit FROM reference_prices WHERE mode=? ORDER BY vendor,name,id", (mode,))]


def upsert(db, mode, rows):
    for r in rows:
        db.execute("""INSERT INTO reference_prices
            (mode,name,name_key,price,currency,vendor,vendor_key,unit,unit_key) VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(mode,name_key,currency,vendor_key,unit_key) DO UPDATE SET
            name=excluded.name,price=excluded.price,vendor=excluded.vendor,unit=excluded.unit""",
            (mode,r.name,norm(r.name),str(r.price),r.currency,r.vendor,norm(r.vendor),r.unit,unit_key(r.unit)))


def match_price(name, rows):
    target = norm(name)
    if not target:
        return None, "unmatched", 0
    exact = [r for r in rows if norm(r["name"]) == target]
    if len(exact) == 1:
        return exact[0], "exact", 1
    if len(exact) > 1:
        return None, "ambiguous", 0
    # Do not match different sizes, SKUs or capacities expressed as digits.
    numbers = re.findall(r"\d+", target)
    candidates = []
    for r in rows:
        normalized = norm(r["name"])
        if re.findall(r"\d+", normalized) != numbers:
            continue
        score = max(SequenceMatcher(None,target,normalized).ratio(),
                    SequenceMatcher(None," ".join(sorted(target.split())), " ".join(sorted(normalized.split()))).ratio())
        candidates.append((score,r))
    candidates.sort(key=lambda x:x[0],reverse=True)
    if not candidates or candidates[0][0] < .88:
        return None,"unmatched",0
    score,r = candidates[0]
    if len(candidates)>1 and score-candidates[1][0]<.045:
        return None,"ambiguous",round(score,3)
    return r,"fuzzy",round(score,3)


def price_audit(doc: Document, prices):
    result = {"currency":doc.currency,"overpayment":"0.00","matched":0,"unmatched":0,"rows":[],"warnings":[]}
    if doc.doc_type not in ("Рахунок","Накладна"):
        return result
    pool = [r for r in prices if norm(r["vendor"]) == norm(doc.vendor_name) and r["currency"] == doc.currency and doc.vendor_name and doc.currency]
    total = Decimal(0)
    for index,item in enumerate(doc.items,1):
        # Never compare different units; missing reference units require manual verification.
        candidates = [r for r in pool if unit_key(r["unit"]) and unit_key(r["unit"]) == unit_key(item.unit)]
        r,status,score = match_price(item.name,candidates)
        row = {"index":index,"name":item.name,"status":status,"confidence":score,"reference_price":None,"overpayment":"0.00","reference_name":None}
        if not r or item.price is None or item.quantity is None:
            result["unmatched"]+=1
            if r:
                row["status"]="incomplete"
            result["rows"].append(row)
            continue
        delta=money(max(Decimal(0),(item.price-Decimal(r["price"]))*item.quantity))
        total+=delta
        result["matched"]+=1
        row.update(reference_price=r["price"],reference_name=r["name"],overpayment=str(delta))
        if delta:
            result["warnings"].append(f"КРИТИЧНО · Прайс: позиція {index} «{item.name}» — ціна {item.price} замість {r['price']}, потенційна переплата {delta:.2f} {doc.currency}." + (" Нечіткий збіг — підтвердіть номенклатуру." if status=="fuzzy" else ""))
        result["rows"].append(row)
    result["overpayment"]=str(money(total))
    if total:
        result["warnings"].append(f"КРИТИЧНО · Прайс: загальна потенційна переплата {total:.2f} {doc.currency} (лише зіставлені позиції).")
    return result


def math_amount(doc):
    # Conservative discrepancy metric: do not double count a row error and grand-total mismatch.
    row_delta = sum((abs(money(i.total)-money(i.quantity*i.price)) for i in doc.items
                     if None not in (i.total,i.quantity,i.price)),Decimal(0))
    total_delta = abs(money(doc.total_amount)-sum((money(i.total) for i in doc.items),Decimal(0))) if doc.total_amount is not None and doc.items and all(i.total is not None for i in doc.items) else Decimal(0)
    return str(money(max(row_delta,total_delta)))


ALIASES = {
    "name": "name", "товар":"name", "назва":"name", "назва товару":"name", "найменування":"name",
    "price":"price","ціна":"price","затверджена ціна":"price",
    "currency":"currency","валюта":"currency",
    "vendor":"vendor","supplier":"vendor","постачальник":"vendor","контрагент":"vendor",
    "unit":"unit","од":"unit","одиниця":"unit","одиниця виміру":"unit",
}


def parse_file(filename, encoded):
    try:
        raw=base64.b64decode(encoded,validate=True)
        if not raw or len(raw)>5*1024*1024:
            raise ValueError("Розмір прайсу до 5 МБ.")
        ext=Path(filename).suffix.lower()
        if ext==".csv":
            text=raw.decode("utf-8-sig")
            dialect=csv.Sniffer().sniff(text[:4096],delimiters=",;\t")
            source=csv.reader(io.StringIO(text),dialect)
        elif ext==".xlsx":
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if sum(i.file_size for i in archive.infolist())>30*1024*1024:
                    raise ValueError("Розпакований Excel завеликий.")
            book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
            sheet=book.active
            if (sheet.max_column or 0)>30 or (sheet.max_row or 0)>1001:
                book.close()
                raise ValueError("До 1000 рядків / 30 колонок.")
            source=list(sheet.iter_rows(values_only=True,max_row=min(sheet.max_row or 1001,1002),max_col=min(sheet.max_column or 30,30)))
            book.close()
        else:
            raise ValueError("Підтримуються CSV та XLSX.")
        iterator=iter(source)
        headers=[ALIASES.get(norm(str(x))) for x in next(iterator)]
        required={"name","price","currency","vendor"}
        if not required.issubset(headers) or len([x for x in headers if x])!=len(set(x for x in headers if x)):
            raise ValueError("Потрібні однозначні колонки name, price, currency, vendor; unit рекомендована.")
        rows=[]
        for index,values in enumerate(iterator,2):
            if not any(v is not None and str(v).strip() for v in values):
                continue
            if index>1001 or len(rows)>=1000:
                raise ValueError("До 1000 рядків.")
            row={k:str(v).strip() if v is not None else "" for k,v in zip(headers,values) if k}
            if any(v.startswith("=") for v in row.values()):
                raise ValueError(f"Формула в рядку {index}; потрібні значення.")
            row["price"]=row.get("price","").replace(" ","").replace(",",".")
            try:
                rows.append(ReferencePrice.model_validate(row))
            except ValidationError as exc:
                raise ValueError(f"Некоректний рядок {index}.") from exc
        if not rows:
            raise ValueError("Прайс порожній.")
        return rows
    except (UnicodeError, csv.Error, zipfile.BadZipFile, StopIteration, KeyError, InvalidOperation, TypeError) as exc:
        raise ValueError("Не вдалося прочитати CSV/XLSX.") from exc

class PricePreview(StrictModel):
    rows: list[ReferencePrice] = Field(max_length=1000)
    demo_id: str = Field(default="df-003",max_length=30)
