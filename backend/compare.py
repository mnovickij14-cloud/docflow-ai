from decimal import Decimal

def compare(docs):
    def basket(d):
        # A sorted multiset includes unit and quantity, not just item name.
        if not d["items"] or any(i["quantity"] is None for i in d["items"]):
            return None
        return sorted((i["name"].casefold().strip(), i["unit"].casefold().strip(), Decimal(i["quantity"])) for i in d["items"])
    first = basket(docs[0])
    currency = docs[0]["currency"]
    comparable = bool(first and currency and all(basket(d) == first and d["currency"] == currency and d["total_amount"] is not None for d in docs))
    eligible = [d for d in docs if not d["math_warnings"] and not d["audit_warnings"]] if comparable else []
    best = min(eligible, key=lambda d: Decimal(d["total_amount"])) if eligible else None
    rows = [{"id": d["id"], "vendor": d["vendor_name"], "number": d["doc_number"], "total": d["total_amount"], "currency": d["currency"],
             "terms": d["terms"], "items": d["items"], "warnings": d["audit_warnings"]} for d in docs]
    recommendation = (f"За ціною серед пропозицій без виявлених зауважень: {best['vendor_name']} — {best['total_amount']} {currency}. Перевірте умови оплати й доставки перед погодженням."
                      if best else "Автоматичну рекомендацію не сформовано: різні кошики/валюти, неповні дані або ризики. Потрібна ручна перевірка.")
    return {"rows": rows, "comparable": comparable, "recommended_id": best["id"] if best else None, "recommendation": recommendation}
