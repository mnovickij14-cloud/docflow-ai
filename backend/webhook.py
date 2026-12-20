"""Server-configured outbound integration. No browser-supplied URLs."""
import hashlib
import hmac
import json
import ipaddress
import re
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


DESTINATIONS = {"default": "Webhook / CRM", "sheets": "Google Sheets", "crm": "CRM / ERP"}


def destination_config(destination):
    if destination == "sheets":
        return os.getenv("SHEETS_WEBHOOK_URL", "").strip(), os.getenv("SHEETS_WEBHOOK_SECRET", "")
    if destination == "crm":
        return os.getenv("CRM_WEBHOOK_URL", "").strip(), os.getenv("CRM_WEBHOOK_SECRET", "")
    return os.getenv("WEBHOOK_URL", "").strip(), os.getenv("WEBHOOK_SECRET", "")


def status():
    return {key: bool(destination_config(key)[0] and (key != "sheets" or destination_config(key)[1])) for key in DESTINATIONS}


def deliver(doc, mode, client=None, destination="default"):
    if destination not in DESTINATIONS:
        raise ValueError("Невідомий отримувач.")
    data=payload(doc)
    warnings=doc["audit_warnings"]
    result={"simulated":mode=="demo","destination":DESTINATIONS[destination],"status_code":422 if warnings else 200,
            "payload":data,"sent":False}
    if mode=="demo":
        result["message"]="Потрібна ручна перевірка перед передачею." if warnings else "Симульовано успішний прийом JSON. Зовнішніх запитів немає."
        return result
    if warnings:
        result["message"]="Передачу заблоковано: документ містить зауваження. Перевірте та отримайте виправлений документ."
        return result
    url, secret=destination_config(destination)
    if not url:
        result.update(status_code=503,message="Отримувач не налаштований. Дані не відправлено.")
        return result
    try:
        parsed=checked_url(url)
        google=parsed.hostname=="script.google.com"
        if destination == "sheets" and not google:
            raise ValueError("Google Sheets потребує URL Apps Script.")
        if google and not secret:
            raise ValueError("Для Google Apps Script задайте WEBHOOK_SECRET.")
        body={**data}
        if secret and (google or destination == "default"):
            body["webhook_secret"]=secret
        headers={"Idempotency-Key":doc["id"]}
        if secret and destination != "crm":
            headers["X-DocFlow-Secret"]=secret
        if destination == "crm":
            header=os.getenv("CRM_AUTH_HEADER", "Authorization").strip()
            value=os.getenv("CRM_AUTH_VALUE", "")
            if value:
                if not re.fullmatch(r"(?:Authorization|X-[A-Za-z0-9-]{1,60})", header, re.I) or header.lower() in {"x-docflow-signature", "x-docflow-secret"} or any(c in value for c in "\r\n"):
                    raise ValueError("Некоректний заголовок CRM.")
                headers[header]=value
            if secret:
                # Signature covers the exact bytes transmitted, with no secret in the payload.
                encoded=json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
                headers["X-DocFlow-Signature"]="sha256="+hmac.new(secret.encode(),encoded,hashlib.sha256).hexdigest()
                headers["Content-Type"]="application/json"
        with (httpx.Client(timeout=20,follow_redirects=False,trust_env=False) if client is None else client) as http:
            # Do not follow general redirects. Google ContentService returns a one-time GET URL.
            response=http.post(url,content=encoded,headers=headers) if destination=="crm" and secret else http.post(url,json=body,headers=headers)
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
