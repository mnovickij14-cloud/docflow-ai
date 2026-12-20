"""Server-configured outbound integration. No browser-supplied URLs."""
import ipaddress
import os
import socket
from urllib.parse import urlparse
import httpx


def payload(doc):
    # Maintain previous event structure; add a spreadsheet-ready structured row.
    row = [doc["id"], doc["doc_date"], doc["doc_number"], doc["vendor_name"], doc["doc_type"],
           doc["total_amount"], doc["currency"], doc.get("math_discrepancy","0.00"),
           doc.get("price_audit",{}).get("overpayment","0.00"), " | ".join(doc["audit_warnings"])]
    return {"event":"document.processed","schema_version":1,"document":doc,"sheets_row":row}


def checked_url(url):
    parsed=urlparse(url)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.port not in (None,443):
        raise ValueError("WEBHOOK_URL має бути публічним HTTPS URL без облікових даних або фрагмента.")
    host=parsed.hostname
    if host.lower()=="localhost" or host.endswith(".local"):
        raise ValueError("Локальні адреси webhook заборонені.")
    try:
        addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("Домен webhook не знайдено.") from exc
    if not addresses or any(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in addresses):
        raise ValueError("Приватні або службові IP webhook заборонені.")
    return parsed


def deliver(doc, mode, client=None):
    data=payload(doc)
    warnings=doc["audit_warnings"]
    result={"simulated":mode=="demo","destination":"CRM / 1C","status_code":422 if warnings else 200,
            "payload":data,"sent":False}
    if mode=="demo":
        result["message"]="Потрібна ручна перевірка перед передачею." if warnings else "Симульовано успішний прийом JSON. Зовнішніх запитів немає."
        return result
    if warnings:
        result["message"]="Передачу заблоковано: документ містить зауваження. Перевірте та отримайте виправлений документ."
        return result
    url=os.getenv("WEBHOOK_URL","").strip()
    if not url:
        result.update(status_code=503,message="WEBHOOK_URL не налаштовано. Дані не відправлено.")
        return result
    try:
        parsed=checked_url(url)
        secret=os.getenv("WEBHOOK_SECRET","")
        google=parsed.hostname=="script.google.com"
        if google and not secret:
            raise ValueError("Для Google Apps Script задайте WEBHOOK_SECRET.")
        body={**data}
        if secret:
            body["webhook_secret"]=secret
        headers={"Idempotency-Key":doc["id"]}
        if secret:
            headers["X-DocFlow-Secret"]=secret
        with (httpx.Client(timeout=20,follow_redirects=False,trust_env=False) if client is None else client) as http:
            # Do not follow general redirects. Google ContentService returns a one-time GET URL.
            response=http.post(url,json=body,headers=headers)
            if response.status_code in (302,303) and google:
                location=response.headers.get("location","")
                redirect=checked_url(location)
                if redirect.hostname!="script.googleusercontent.com":
                    raise ValueError("Неприпустиме перенаправлення Google.")
                response=http.get(location)
            accepted=200<=response.status_code<300
            if google and accepted:
                try: accepted=response.json().get("ok") is True
                except (ValueError,AttributeError): accepted=False
        result.update(sent=accepted,status_code=response.status_code,message="Зовнішній сервіс підтвердив прийом." if accepted else "Зовнішній сервіс не підтвердив прийом. Перевірте його журнал.")
    except (ValueError,httpx.HTTPError,OSError):
        result.update(status_code=502,message="Webhook недоступний або небезпечна конфігурація. Перевірте налаштування й журнал отримувача; повтор може створити дублікат.")
    return result
