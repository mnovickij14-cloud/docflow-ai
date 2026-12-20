from .models import Document

# Fictional vendors and business documents, deliberately comparable baskets.
SAMPLES = {
    "df-001": {
        "doc_type": "Комерційна пропозиція", "vendor_name": "ТОВ «Офіс Партнер»", "doc_number": "КП-2026-041", "doc_date": "2026-12-18",
        "items": [
            {"name": "Папір А4, 500 арк.", "quantity": 20, "unit": "пач", "price": 180, "total": 3600},
            {"name": "Тонер картридж", "quantity": 4, "unit": "шт", "price": 1250, "total": 5000},
            {"name": "Папка-реєстратор", "quantity": 10, "unit": "шт", "price": 110, "total": 1100}],
        "total_amount": 9700, "currency": "UAH", "terms": "Оплата 50% аванс, доставка включена, 3 робочі дні.", "audit_warnings": [],
    },
    "df-002": {
        "doc_type": "Комерційна пропозиція", "vendor_name": "ТОВ «Промо Саплай»", "doc_number": "КП-2026-087", "doc_date": "2026-12-19",
        "items": [
            {"name": "Папір А4, 500 арк.", "quantity": 20, "unit": "пач", "price": 165, "total": 3300},
            {"name": "Тонер картридж", "quantity": 4, "unit": "шт", "price": 1200, "total": 4800},
            {"name": "Папка-реєстратор", "quantity": 10, "unit": "шт", "price": 105, "total": 1050}],
        "total_amount": 9150, "currency": "UAH", "terms": "Оплата після отримання, доставка включена, 5 робочих днів.", "audit_warnings": [],
    },
    "df-003": {
        "doc_type": "Рахунок", "vendor_name": "ТОВ «Нова Комплектація»", "doc_number": "РН-2026-112", "doc_date": "2026-12-19",
        "items": [
            {"name": "Папір А4, 500 арк.", "quantity": 20, "unit": "пач", "price": 170, "total": 3400},
            {"name": "Тонер картридж", "quantity": 4, "unit": "шт", "price": 1200, "total": 5300},
            {"name": "Папка-реєстратор", "quantity": 10, "unit": "шт", "price": 100, "total": 1000}],
        "total_amount": 9700, "currency": "UAH", "terms": "100% передоплата; дата доставки не зазначена.",
        "audit_warnings": ["Не погоджено строк доставки."],
    },
}


def sample_text(id: str) -> str:
    d = SAMPLES[id]
    rows = [f"{d['doc_type']} № {d['doc_number']} від {d['doc_date']}", d["vendor_name"]]
    rows += [f"{i['name']} | {i['quantity']} {i['unit']} × {i['price']} = {i['total']} грн" for i in d["items"]]
    return "\n".join(rows + [f"До сплати: {d['total_amount']} грн", d["terms"]])


def sample(id: str) -> Document:
    return Document.model_validate(SAMPLES[id])
