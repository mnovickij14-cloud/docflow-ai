"""Optional private Telegram long-polling worker: python -m backend.telegram_bot."""
import base64
import logging
import os
import re
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
import httpx
from dotenv import load_dotenv

from . import storage, ingestion, analyzer, approvals, workspace
from .models import ProcessRequest

log=logging.getLogger("docflow.telegram")
MAX_FILE=analyzer.MAX_FILE


def configure_render_webhook(enable_approvals=False):
    """Opt-in setup on Render. Never replace another service's webhook."""
    if os.getenv("TELEGRAM_AUTO_WEBHOOK") != "1":
        return False
    token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    secret=os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    allowed={x.strip() for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()}
    base=os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    parsed=urlsplit(base)
    if (not token or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",secret)
            or not allowed or not all(x.isdecimal() for x in allowed)
            or not os.getenv("ANTHROPIC_API_KEY") or not os.getenv("APP_TOKEN")
            or parsed.scheme!="https" or not parsed.hostname
            or not parsed.hostname.endswith(".onrender.com") or parsed.netloc!=parsed.hostname
            or parsed.path or parsed.query or parsed.fragment):
        log.warning("Telegram automatic webhook: missing or invalid configuration")
        return False
    target=base+"/api/telegram/webhook"
    try:
        with httpx.Client(timeout=8,trust_env=False) as client:
            bot=Bot(token,allowed,client=client)
            info=bot.call("getWebhookInfo")
            if info.get("url") and info["url"]!=target:
                log.warning("Telegram automatic webhook: another service already configured")
                return False
            bot.call("setWebhook",url=target,secret_token=secret,allowed_updates=["message","callback_query"] if enable_approvals else ["message"])
            log.info("Telegram webhook registered")
            return True
    except Exception as exc:
        log.warning("Telegram automatic webhook failed: %s",type(exc).__name__)
        return False


def transcribe_voice(raw):
    key=os.getenv("OPENAI_TRANSCRIPTION_API_KEY","")
    if not key:
        raise ValueError("Голосові заявки потребують OPENAI_TRANSCRIPTION_API_KEY. Надішліть текст або файл.")
    with httpx.Client(timeout=60,trust_env=False) as client:
        r=client.post("https://api.openai.com/v1/audio/transcriptions",
                      headers={"Authorization":"Bearer "+key},
                      data={"model":"gpt-4o-mini-transcribe","language":"uk"},
                      files={"file":("voice.ogg",raw,"audio/ogg")})
        r.raise_for_status()
        text=r.json().get("text","").strip()
    if not text:
        raise ValueError("Не вдалося розпізнати голосову заявку.")
    return text


def authorized_update(update, allowed):
    if not isinstance(update,dict):
        return False
    callback=update.get("callback_query")
    message=(callback.get("message") if isinstance(callback,dict) else update.get("message")) or {}
    if not isinstance(message,dict):
        return False
    chat=message.get("chat") or {}
    if not isinstance(chat,dict) or chat.get("type")!="private" or str(chat.get("id")) not in allowed:
        return False
    if callback is not None:
        sender=callback.get("from") or {}
        return isinstance(sender,dict) and str(sender.get("id"))==str(chat.get("id"))
    return True

def approval_keyboard(doc_id):
    # Telegram limits callback_data to 64 bytes; compress the SHA256 ID to 43 chars.
    if not re.fullmatch(r"live-[a-f0-9]{64}",doc_id or ""):
        return None
    ref=base64.urlsafe_b64encode(bytes.fromhex(doc_id[5:])).decode().rstrip("=")
    return {"inline_keyboard":[[
        {"text":"✅ Погодити на оплату","callback_data":"df:a:"+ref},
        {"text":"❌ Відхилити (Претензія)","callback_data":"df:r:"+ref}
    ]]}

def parse_callback(value):
    if not isinstance(value,str) or not re.fullmatch(r"df:[ar]:[A-Za-z0-9_-]{43}",value):
        return None
    raw=base64.urlsafe_b64decode(value[5:]+"=")
    if len(raw)!=32 or base64.urlsafe_b64encode(raw).decode().rstrip("=")!=value[5:]:
        return None
    return "live-"+raw.hex(), "approve" if value[3]=="a" else "reject"


class Bot:
    def __init__(self,token,allowed,client=None,ingest=None,transcribe=None):
        self.token=token
        self.allowed={str(x) for x in allowed}
        self.http=client or httpx.Client(timeout=40,trust_env=False)
        self.ingest=ingest or ingestion.ingest
        self.transcribe=transcribe or transcribe_voice

    def call(self,method,**params):
        r=self.http.post(f"https://api.telegram.org/bot{self.token}/{method}",json=params)
        r.raise_for_status()
        body=r.json()
        if not body.get("ok"):
            raise RuntimeError("Telegram API rejected request")
        return body["result"]

    def download(self,attachment):
        if attachment.get("file_size",0)>MAX_FILE:
            raise ValueError("Максимальний файл — 5 МБ.")
        info=self.call("getFile",file_id=attachment["file_id"])
        path=info.get("file_path","")
        if not path or path.startswith("/") or ".." in PurePosixPath(path).parts or "?" in path or "#" in path:
            raise ValueError("Некоректний шлях файлу Telegram.")
        if info.get("file_size",0)>MAX_FILE:
            raise ValueError("Максимальний файл — 5 МБ.")
        data=bytearray()
        with self.http.stream("GET",f"https://api.telegram.org/file/bot{self.token}/{path}") as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data)>MAX_FILE:
                    raise ValueError("Максимальний файл — 5 МБ.")
        if not data:
            raise ValueError("Порожній файл.")
        return bytes(data)

    def reply(self,chat_id,text):
        return self.call("sendMessage",chat_id=chat_id,text=text[:4000])

    def handle_callback(self, callback):
        chat=callback["message"]["chat"]
        chat_id=str(chat["id"])
        cb_id=callback.get("id")
        if not isinstance(cb_id,str):
            return None
        target=parse_callback(callback.get("data"))
        if not target:
            return self.call("answerCallbackQuery",callback_query_id=cb_id,text="Невідома дія.")
        doc_id,decision=target
        try:
            result=approvals.apply(approvals.Decision(doc_id=doc_id,decision=decision),source="Telegram")
        except (LookupError,workspace.WorkspaceError) as exc:
            return self.call("answerCallbackQuery",callback_query_id=cb_id,text=str(exc)[:190],show_alert=True)
        self.call("answerCallbackQuery",callback_query_id=cb_id,text="Рішення зафіксовано.")
        if result["complaint"]:
            draft="Чернетка претензії (не надіслана):\n\n"+result["complaint"]
            for i in range(0,len(draft),3800):
                self.reply(chat_id,draft[i:i+3800])
        else:
            self.reply(chat_id,"Погоджено на оплату: внутрішній статус. Платіж не здійснено.")
        # Make old buttons inert visually after a decision. Server also rejects conflicting replays.
        try:
            self.call("editMessageReplyMarkup",chat_id=chat_id,message_id=callback["message"]["message_id"],reply_markup={"inline_keyboard":[]})
        except Exception:
            log.info("Telegram keyboard refresh skipped")
        return result

    def handle(self,update):
        if not authorized_update(update,self.allowed):
            return None
        if update.get("callback_query"):
            return self.handle_callback(update["callback_query"])
        message=update.get("message",{})
        chat=message.get("chat",{})
        chat_id=str(chat.get("id",""))
        if chat.get("type")!="private" or chat_id not in self.allowed:
            return None
        text=message.get("text","").strip()
        if text.startswith("/"):
            return self.reply(chat_id,"DocFlow AI · Приватний прийом документів. Надішліть фото, PDF, текст або (за умови налаштування) голосову заявку. Файл до 5 МБ. Документи обробляються Claude; голос — додатковим сервісом транскрипції, якщо ввімкнено.")
        try:
            if message.get("photo"):
                photo=message["photo"][-1]
                raw=self.download(photo)
                data=ProcessRequest(mode="live",filename="telegram-photo.jpg",file_base64=base64.b64encode(raw).decode())
            elif message.get("document"):
                attachment=message["document"]
                name=Path(attachment.get("file_name","document")).name
                if Path(name).suffix.lower() not in analyzer.MEDIA:
                    raise ValueError("Підтримуються PDF, PNG, JPEG та WebP.")
                raw=self.download(attachment)
                data=ProcessRequest(mode="live",filename=name,file_base64=base64.b64encode(raw).decode())
            elif message.get("voice"):
                if self.transcribe is transcribe_voice and not os.getenv("OPENAI_TRANSCRIPTION_API_KEY"):
                    raise ValueError("Голосові заявки не налаштовано. Надішліть текст або файл.")
                data=ProcessRequest(mode="live",text=self.transcribe(self.download(message["voice"])))
            elif text:
                data=ProcessRequest(mode="live",text=text)
            else:
                return self.reply(chat_id,"Надішліть фото документа, PDF, текст або голосову заявку.")
            doc=self.ingest(data,source="Telegram · "+(data.filename or "заявка"))
        except ValueError:
            return self.reply(chat_id,"Документ не оброблено. Перевірте формат, розмір до 5 МБ та налаштування голосових заявок.")
        except ingestion.BusyError:
            return self.reply(chat_id,"AI зайнятий. Повторіть пізніше.")
        except Exception as exc:
            log.warning("Telegram ingestion failed: %s",type(exc).__name__)
            return self.reply(chat_id,"Не вдалося обробити документ. Перевірте API та повторіть пізніше.")
        keyboard=approval_keyboard(doc.get("id")) if doc.get("doc_type") in ("Рахунок","Накладна") else None
        if keyboard:
            return self.call("sendMessage",chat_id=chat_id,text=report(doc)[:4000],reply_markup=keyboard)
        return self.reply(chat_id,report(doc))

    def run(self):
        offset=None
        while True:
            try:
                params={"timeout":25,"allowed_updates":["message","callback_query"]}
                if offset is not None: params["offset"]=offset
                for update in self.call("getUpdates",**params):
                    try:
                        self.handle(update)
                    except Exception as exc:
                        log.warning("Telegram update failed: %s",type(exc).__name__)
                    offset=update["update_id"]+1
            except Exception as exc:
                # Never print exception strings: URLs include the bot token.
                log.warning("Telegram polling failed: %s",type(exc).__name__)
                time.sleep(5)


def report(doc):
    lines=["DocFlow AI · Документ оброблено",f"{doc['doc_type']} · {doc.get('doc_number') or 'без номера'}",
           f"Контрагент: {doc.get('vendor_name') or 'невідомо'}",
           f"Сума: {doc.get('total_amount') or '—'} {doc.get('currency') or ''}",
           f"Арифметичні розбіжності: {doc.get('math_discrepancy','0.00')}",
           f"Потенційна переплата за прайсом: {doc.get('price_audit',{}).get('overpayment','0.00')} {doc.get('currency') or ''}",
           f"Позицій: {len(doc.get('items',[]))}","Зауваження:"]
    lines += ["• "+w for w in doc.get("audit_warnings",[])] or ["Немає виявлених зауважень."]
    lines.append("Запис збережено в LIVE-реєстрі. Перевірте дані перед оплатою.")
    return "\n".join(lines)


def main():
    load_dotenv(Path(__file__).resolve().parents[1]/".env")
    token=os.getenv("TELEGRAM_BOT_TOKEN","").strip()
    allowed={x.strip() for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS","").split(",") if x.strip()}
    if not token:
        print("Telegram worker disabled: TELEGRAM_BOT_TOKEN not set.")
        return
    if not allowed or any(not x.isdigit() for x in allowed) or not os.getenv("ANTHROPIC_API_KEY") or not os.getenv("APP_TOKEN"):
        print("Telegram worker requires private numeric TELEGRAM_ALLOWED_CHAT_IDS, ANTHROPIC_API_KEY and APP_TOKEN.")
        return
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    storage.init()
    bot=Bot(token,allowed)
    try: bot.run()
    finally: bot.http.close()


if __name__=="__main__":
    main()
