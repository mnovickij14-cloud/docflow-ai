# DocFlow AI

**Intelligent document processing & procurement assistant** · FastAPI · SQLite · Anthropic Claude Vision · pypdf · openpyxl

Українська інструкція нижче / English documentation follows.

## 🇺🇦 Опис

DocFlow AI — самодостатній MVP для автоматизації вхідних рахунків, накладних, комерційних пропозицій, заявок із чатів і договорів. Додаток витягує реквізити та позиції в структуровані дані, знаходить арифметичні розбіжності, формує тендерне порівняння, експортує Excel і демонструє передачу JSON до CRM/ERP.

### Функціональність

- **DEMO:** три вигадані документи автоматично створюються в SQLite при першому запуску. Доступний увесь демонстраційний сценарій без Claude, ключа чи витрат. Два КП мають однаковий кошик; третій документ містить помилку 500 грн: 4 × 1200 = 4800, а в джерелі 5300. DEMO використовує заготовлені структуровані дані, а не імітує розпізнавання довільних файлів.
- **LIVE:** PDF (до 20 сторінок, без шифрування), PNG/JPEG/WebP або текст. Ліміт файлу 5 МБ, тексту 100 000 символів. pypdf витягує текст; Claude одержує сам PDF для аналізу сканів та макета, або зображення через base64. Примусовий tool call зі схемою Pydantic забезпечує валідацію JSON; невідомі значення — null. Сирі файли не зберігаються. Структуровані записи зберігаються у SQLite, повторні ідентичні запити використовують результат із бази.
- **Аудит:** Python Decimal перевіряє кожен рядок, округлення до 0,01 і суму рядків. Джерельні цифри не виправляються автоматично. ПДВ, доставка та знижки можуть пояснювати розбіжність загальної суми; потрібна ручна перевірка. AI-зауваження окремі від математичних.
- **Тендер:** 2–3 різні документи одного режиму. Позиції, ціни, валюти, умови, зауваження. Локальна рекомендація тільки при збігу кошиків (назва, одиниця, кількість), валюти та відсутності зауважень у кандидата. LIVE доповнює результат текстовим аналізом Claude, а при недоступності API залишається локальне порівняння.
- **Excel:** усі або один документ; три листи «Документи», «Позиції», «Аудит». Числа — числові комірки; рядки з документів не виконуються як формули.
- **CRM / 1C / Google Sheets / Make / n8n:** DEMO симулює передачу; LIVE виконує HTTPS POST на налаштований WEBHOOK_URL після підтвердження. Документи з зауваженнями блокуються.
- **Інтерфейс:** адаптивна тема R-ONE Blue Neon (темна та світла), огляд, пошук і фільтри, деталі документа, тендер, інтеграції. Локальні CSS/JS замість стороннього Tailwind CDN для уникнення зовнішніх скриптів у сесії роботи з документами.

### Робочий простір CRM (1.2–2.0)

- Вхідні: нові документи, зауваження та термінові задачі.
- Воронка: Вхідні → На перевірці → Перевірено → Архів; ручний статус не означає дозволу на оплату.
- Контрагенти: картки з документами, кількістю зауважень і сумами окремо за валютами.
- Задачі з датами, фільтрами виконання й прострочення; нотатки та журнал дій.
- Глобальний пошук (Cmd/Ctrl+K), пошук за позиціями, фільтри типу й етапу.
- DEMO: зміни робочого простору лише в пам'яті вкладки (скидаються після перезавантаження). LIVE: SQLite та існуючий APP_TOKEN. API: GET /api/workspace, POST /api/workspace/action. Вихідні суми документів не змінюються.
- macOS: після встановлення залежностей двічі натисніть `start-docflow.command`, залишивши термінал відкритим.

### DocFlow 2.0 — закупівлі та інтеграції

**Contract & Price Audit.** SQLite `reference_prices` містить назву, ціну (Decimal), валюту, постачальника й одиницю виміру; окрема таблиця `document_price_audits` зберігає історичний знімок звірки. Імпорт CSV UTF-8 (кома, крапка з комою або табуляція), XLSX (перший лист, до 1000 рядків і 5 МБ); заголовки `name,price,currency,vendor,unit` або українські: назва товару, ціна, валюта, постачальник, од. У LIVE імпорт атомарно додає/оновлює позиції. Формули відхиляються. Нечіткий пошук: точна нормалізація контрагента, валюти й одиниці, однакові числові частини назви та консервативний поріг подібності 0,88; близькі альтернативи відсіюються. Без одиниці чи надійного збігу — ручна перевірка. Для рахунків та накладних переплата = max(ціна документа − еталон, 0) × кількість з округленням до копійок; нечіткий збіг потребує підтвердження. Зміни довідника не переписують історичні аудити. Ціни мають бути на однаковій податковій і договірній основі.

DEMO має 10 еталонних позицій та окремий тест: натисніть «Приклад: тонер по 1 100 грн», далі «Перевірити демо-рахунок» — 400 грн потенційної переплати. Початкові три документи незмінні, зокрема арифметична помилка 500 грн; початковий KPI прайсу — 0 грн. Редагування та імпорт DEMO є тимчасовими в пам’яті вкладки; тест звірки не зберігає дані на сервері, не змінює історичний KPI.

**KPI.** GET /api/analytics підраховує всі записи SQLite, навіть якщо таблиця UI обмежена 500 записами. Арифметична розбіжність — максимальна з суми абсолютних розбіжностей рядків і розбіжності загального підсумку, щоб не дублювати одну помилку. Переплата — сума за зіставленими позиціями, а не підтверджена економія або факт платежу. Валюти не змішуються; головні картки — UAH, інші валюти окремо. Режим LIVE оновлюється на дашборді кожні 15 секунд.

**Telegram.** Створіть бота через BotFather, задайте `TELEGRAM_BOT_TOKEN` і `TELEGRAM_ALLOWED_CHAT_IDS` (через кому, числові ID дозволених особистих чатів), а також ANTHROPIC_API_KEY та APP_TOKEN у .env. Не додавайте токени до Git. Запустіть Web Service та окремий термінал у тій самій папці:

```bash
source .venv/bin/activate
python -m backend.telegram_bot
```

Бот використовує long polling, приймає текст, фото, PDF, PNG/JPEG/WebP до 5 МБ, працює через спільний ingestion pipeline та SQLite, повертає підсумок аудиту. Не запускайте два poller-и одного бота, вимкніть попередній webhook перед стартом long polling. Голосові повідомлення опціональні: задайте `OPENAI_TRANSCRIPTION_API_KEY` для транскрипції OGG через OpenAI, яка передає аудіо цьому сервісу та може коштувати грошей. Без ключа голос не обробляється, текст/фото/PDF працюють штатно. Без Telegram токена воркер завершується без помилки. Лише дозволені приватні чати можуть витрачати API-баланс. На Render безкоштовний вебсервіс може засинати, а окремий воркер має бачити ту саму БД; для реального постійного прийому потрібен один постійний сервер/спільне сховище, не два незалежні безкоштовні сервіси з локальними SQLite-файлами.

**LIVE webhook.** У .env вкажіть `WEBHOOK_URL=https://...` (публічний HTTPS, Google Apps Script Web App, Make або n8n). За потреби додайте `WEBHOOK_SECRET`; для Google він обов’язковий. Перезапустіть сервер. URL керується лише адміністратором через змінну середовища, не публічним UI. Авторизований користувач вибирає документ і підтверджує відправлення; DEMO не робить жодних зовнішніх запитів. Payload містить event, schema_version, document, sheets_row, а при налаштуванні — webhook_secret. Idempotency-Key = ID документа. Секрет не відображається в UI. Заборонені приватні адреси, не-HTTPS і довільні редиректи; дозволено спеціальний GET-редирект Google ContentService. Відповідь фіксується у журналі дій. Зауваження блокують передачу. Не повторюйте невизначені доставки без перевірки отримувача; використовуйте idempotency key.

#### Google Sheets — 10 рядків Google Apps Script

1. Створіть вкладку `DocFlow` у своїй таблиці. У Розширення → Apps Script вставте скрипт нижче.
2. У Project Settings → Script Properties задайте `SHEET_ID` (ID Google Таблиці) та `WEBHOOK_SECRET` (довгий випадковий секрет, однаковий із .env).
3. Deploy → New deployment → Web app; виконувати від свого імені. Надати доступ до URL для зовнішнього виклику (якщо дозволяє політика Workspace). Секрет обов’язковий. Скопіюйте HTTPS /exec URL у WEBHOOK_URL, перезапустіть DocFlow і надішліть документ без зауважень із LIVE. Заголовки створяться автоматично, ID документа запобігає дублюванню. Для Make/n8n налаштуйте аналогічну перевірку секрету й ID.

```javascript
function doPost(e) {
  const p=JSON.parse(e.postData.contents), cfg=PropertiesService.getScriptProperties(), secret=cfg.getProperty('WEBHOOK_SECRET');
  const out=x=>ContentService.createTextOutput(JSON.stringify(x)).setMimeType(ContentService.MimeType.JSON);
  if(!secret||p.webhook_secret!==secret||!Array.isArray(p.sheets_row)||p.sheets_row.length!==10) return out({ok:false});
  const sh=SpreadsheetApp.openById(cfg.getProperty('SHEET_ID')).getSheetByName('DocFlow'), lock=LockService.getScriptLock(); lock.waitLock(10000);
  try { if(!sh.getLastRow()) sh.appendRow(['ID','Дата','Номер','Постачальник','Тип','Сума','Валюта','Арифметика','Переплата','Зауваження']);
    const r=p.sheets_row, exists=sh.getLastRow()>1&&sh.getRange(2,1,sh.getLastRow()-1,1).createTextFinder(String(r[0])).matchEntireCell(true).findNext();
    if(!exists) sh.appendRow(r.map((v,i)=>v==null?'':[5,7,8].includes(i)&&v!==''&&Number.isFinite(Number(v))?Number(v):typeof v==='string'&&/^\s*[=+@-]/.test(v)?"'"+v:v));
    return out({ok:true,duplicate:!!exists}); } finally { lock.releaseLock(); }
}
```

Документація API: [Telegram Bot API](https://core.telegram.org/bots/api), [Google Apps Script Web Apps](https://developers.google.com/apps-script/guides/web). Для зовнішньої передачі використовуйте тільки дозволені корпоративні документи. Випробування з реальними акаунтами потрібні після налаштування секретів; автоматичні тести імітують зовнішні сервіси.

### Локальний запуск (Python 3.13 рекомендовано)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Windows: активація `.venv\Scripts\activate`.
Відкрийте http://127.0.0.1:8010. Перший запуск — DEMO; жодні секрети не потрібні.

Для LIVE скопіюйте `.env.example` у `.env` та заповніть власні значення:

```dotenv
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-haiku-4-5
APP_TOKEN=
DATABASE_PATH=data/docflow.db
```

Вкажіть модель із підтримкою Vision/PDF/tool use, доступну вашому Anthropic-акаунту. APP_TOKEN — окремий довгий випадковий пароль; не дорівнює API-ключу. Перезапустіть сервер, натисніть LIVE і введіть APP_TOKEN. Токен не записується в localStorage і після reload треба вводити повторно. LIVE надсилає документи Anthropic, тому користуйтеся тільки дозволеними для зовнішньої обробки даними.

### Деплой на Render

1. Створіть порожній GitHub-репозиторій і завантажте вихідний код (без .env, data, баз і .venv).
2. У Render виберіть New → Blueprint, підключіть репозиторій із render.yaml. Або створіть Python Web Service з командами нижче.
3. Build: `pip install -r requirements.txt`.
4. Start: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`.
5. Health check: `/api/health`. План free, `DATABASE_PATH=/tmp/docflow.db`.
6. Публічний DEMO не потребує секретів. Для приватного LIVE (опціонально) задайте ANTHROPIC_API_KEY, APP_TOKEN та за потреби ANTHROPIC_MODEL через Environment у Render. Не додавайте їх до Git.

Безкоштовна файлова система Render тимчасова: після перезапуску/деплою LIVE-записи можуть зникнути. Три DEMO-записи автоматично відновлюються. Для реальної роботи використовуйте постійне сховище та резервні копії.

### API

| Метод | Endpoint | Призначення |
|---|---|---|
| GET | / | Інтерфейс |
| GET | /api/health | Стан сервісу, доступність LIVE |
| GET | /api/demo | Три демо-приклади |
| GET | /api/documents?mode=demo | Реєстр документів |
| POST | /api/process | Розбір тексту/файлу або демо |
| POST | /api/compare | Порівняння 2–3 документів |
| GET | /api/export/excel?mode=demo | Excel; необов'язковий id |
| POST | /api/webhook/{id}?mode=demo | DEMO simulation / LIVE HTTPS export |
| GET | /api/reference-prices?mode=demo | Перелік еталонних цін |
| POST | /api/reference-prices | LIVE ручне додавання/оновлення |
| POST | /api/reference-prices/import | CSV/XLSX: DEMO preview або LIVE імпорт |
| POST | /api/reference-prices/preview | Незбережений демо-тест звірки |
| GET | /api/analytics?mode=demo | KPI окремо за валютою |
| GET | /api/integrations/status | Стан конфігурації без секретів |
| GET | /openapi.json | Машиночитана схема API |

Для LIVE встановіть `mode=live` у JSON або query (залежно від endpoint) і заголовок `X-App-Token`. Для завантаження файлу POST /api/process приймає JSON з filename та file_base64 (без префіксу data URL). JSON із текстом: `{"mode":"live","text":"Замовлення..." }`. DEMO:

```bash
curl -X POST http://127.0.0.1:8010/api/process -H 'Content-Type: application/json' -d '{"mode":"demo","demo_id":"df-003"}'
curl -X POST http://127.0.0.1:8010/api/compare -H 'Content-Type: application/json' -d '{"ids":["df-001","df-002","df-003"]}'
curl -o docflow.xlsx http://127.0.0.1:8010/api/export/excel
```

Ціна, кількість та суми передаються десятковими рядками (точна арифметика); поля можуть бути null. audit_warnings містить усі зауваження, math_warnings — незалежний аудит, ai_warnings — зауваження екстрактора. Умова `terms` додана для тендерного аналізу.

### Тести та обмеження

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Тести не викликають платний API. Мережеві відповіді Claude імітуються; реальний LIVE потребує ключа й окремого інтеграційного тестування. MVP не є бухгалтерською системою: модель може помилитися в OCR, невідома номенклатура не прирівнюється автоматично, аудит не підтверджує юридичну достовірність або правильність оподаткування. Рішення про закупівлю/оплату приймає людина. Спільний APP_TOKEN — базовий одноорганізаційний доступ, а не багатокористувацька система. Перед комерційним використанням потрібні ролі, журнал доступу, rate limiting, видалення/резервування даних і правила зберігання.

## 🇬🇧 English

DocFlow AI is an MVP for incoming invoices, delivery notes, quotations, chat orders and contracts. It extracts structured data, flags arithmetic inconsistencies, compares suppliers, exports XLSX, and supports simulated or configured real CRM/ERP webhook delivery.

### Procurement integrations (2.0)

Reference prices can be imported from CSV/XLSX or edited manually in LIVE. Conservative fuzzy name matching validates supplier, currency, units and numeric SKU fragments; Decimal calculates positive unit-price differences times quantity. Price audit snapshots stay immutable when the catalog changes. Demo catalog has 10 rows; edit or load the example toner price and preview a 400 UAH potential overpayment without writing to SQLite. Dashboard KPIs show all stored document counts, arithmetic discrepancy amounts and potential reference-price overpayments separately by currency.

Run `python -m backend.telegram_bot` as a separate worker alongside Uvicorn on the same persistent filesystem. Configure TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_CHAT_IDS (private numeric chat IDs), ANTHROPIC_API_KEY and APP_TOKEN. Optional OPENAI_TRANSCRIPTION_API_KEY enables voice transcription; those audio files are sent to OpenAI and may incur cost. Text, photos and PDFs use the common ingestion path. Disabled without token. The worker and Web Service must share SQLite; independent Render free services do not share local files.

Webhook: set WEBHOOK_URL and optional WEBHOOK_SECRET on the server, then explicitly send a clean document in authenticated LIVE. Google Apps Script needs the secret; use the ten-line script above for protected, idempotent Sheets appends. Make/n8n can consume the same JSON and Idempotency-Key. DEMO never sends external requests. Unit tests mock external APIs; live credentials and a real integration test are required.

### CRM workspace (1.2–2.0)

R-ONE inspired inbox, document review pipeline, supplier directory, dated tasks, notes, activity history, global search (Cmd/Ctrl+K), document filters, and dark/light themes. Demo workspace edits are tab-local and reset on reload; authenticated LIVE edits persist in SQLite. Workflow status does not authorize payment or alter extracted document figures. API: GET /api/workspace and POST /api/workspace/action.

### Architecture

```mermaid
flowchart TD
    UI[Browser UI] --> API[FastAPI]
    API --> DEMO[Demo fixtures]
    API --> Extract[Claude Vision / PDF / text]
    Extract --> Validate[Pydantic validation]
    DEMO --> Validate
    Validate --> Store[SQLite]
    Store --> Audit[Decimal audit]
    Audit --> Outputs[Comparison / Excel / webhook]
```

- **Backend:** `backend/main.py` routes/auth/body limits; `analyzer.py` Claude tool extraction and PDF parsing; `models.py` schema and arithmetic; `demo.py` fixtures; `storage.py` SQLite; `compare.py` comparable basket ranking; `export.py` workbook formatting.
- **Frontend:** `frontend/index.html`, `styles.css`, `app.js`; responsive, dependency-free runtime. No external UI scripts on document pages.
- **Demo:** three fictional, pre-extracted documents; two quotes plus an invoice with a deliberately incorrect UAH 500 line total. No arbitrary-document OCR in demo; no API charges.
- **Live:** one PDF/image or text; max 5 MiB, 20 unencrypted PDF pages, 100k text characters. Claude tool-use results are schema-validated; null represents unknown data. Original numbers are preserved. Raw files are not persisted. Exact duplicates reuse stored structured records.
- **Audit:** Decimal arithmetic checks quantities × prices and sum of line totals against printed grand total. Potential tax/discount/shipping adjustments require review. Warnings are not proof of fraud.
- **Tender:** select 2–3 distinct documents. Compare line prices, baskets, totals, currencies, commercial terms and risks. Deterministic lowest-price recommendation is restricted to matching baskets/currencies and candidates without detected warnings. Optional Claude commentary in LIVE.
- **Export:** one document or all listed documents, with three styled worksheets and formula-injection protection.
- **Webhook:** local simulation in DEMO; authenticated LIVE explicit HTTPS export to server-configured URL. No arbitrary browser-supplied outbound URL.

### Quick start

Python 3.13 recommended. Install and start:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Visit http://127.0.0.1:8010. Demo seeds automatically. For live, copy .env.example to .env and configure ANTHROPIC_API_KEY, APP_TOKEN and a supported ANTHROPIC_MODEL. Use the LIVE switch and enter APP_TOKEN; it is held in page memory only. User data sent for live extraction goes to Anthropic. Use only documents you are allowed to process externally.

### Deploy

Push the source to a new GitHub repository, without databases or secrets. Connect it via a Render Blueprint using render.yaml (free plan). Build with `pip install -r requirements.txt`; start with `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. The health check is /api/health. No keys are needed for a public demo. Optionally configure live secrets in the Render environment. Free hosting has ephemeral disk; demo records reseed after restart and live records may be lost. Use durable storage and backups for actual business records.

### Verify

`pip install -r requirements-dev.txt && python -m pytest -q`. See API table above and /openapi.json. POST /api/process accepts JSON containing mode and either text, filename + file_base64, or demo_id. LIVE requires X-App-Token for all protected endpoints. Money is serialized as decimal strings to preserve precision. Claude calls are mocked in automated tests. Real live extraction requires separately testing with a configured API key/model.

This is a single-workspace prototype, not production accounting software. Human review, access roles, usage quotas, retention controls, durable storage and an integration-specific security review are required before production adoption.

## DocFlow 2.1 — Integration Hub / Центр інтеграцій

Google Sheets and CRM have independent destinations. Set `SHEETS_WEBHOOK_URL` (Google Apps Script `/exec`) and `SHEETS_WEBHOOK_SECRET` for Sheets; set `CRM_WEBHOOK_URL` separately for a CRM/ERP or Make/n8n adapter. The legacy `WEBHOOK_URL` works unchanged. Select a destination and document in Integrations, then confirm external delivery. No automatic sharing; demo is offline. For a system's own JSON schema use Make/n8n to map `document` fields to its API; universal transport is not a claim that every CRM accepts the same schema. Optional `CRM_AUTH_HEADER=Authorization` and `CRM_AUTH_VALUE=Bearer <token>` (or X-API-Key) authenticate direct requests. `CRM_WEBHOOK_SECRET` optionally signs exact HTTP request bytes with HMAC-SHA256, header `X-DocFlow-Signature: sha256=<hex>`. `Idempotency-Key` remains document ID. Secrets are never shown in UI results. A distinct `CRM_READ_TOKEN` grants read-only `GET /api/integration/documents` (latest 500) or `/api/integration/documents/{id}`, using `X-CRM-Token`. It does not grant access to admin endpoints. Do not distribute the admin APP_TOKEN to integrations.

Google Sheets і CRM підключаються незалежно; для таблиці використовуйте скрипт вище з секретом SHEETS_WEBHOOK_SECRET. Для CRM зі специфічним форматом даних використовуйте Make/n8n як адаптер полів. API читання має окремий токен. Налаштування виконуються в серверному `.env` / Render Environment, не у публічному браузері.

Telegram: local long polling remains supported. Alternatively set `TELEGRAM_WEBHOOK_SECRET` (random URL-safe token), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_CHAT_IDS` and register Telegram Bot API `setWebhook` with `url=https://<host>/api/telegram/webhook`, `secret_token=<TELEGRAM_WEBHOOK_SECRET>`, `allowed_updates=["message","callback_query"]`. Never run the polling worker at the same time. Private allowlisted chats only, verified Telegram secret, duplicate update protection for seven days. A failed or interrupted synchronous request may need user retry; free Render can cold-start or lose local SQLite. Use persistent storage and an always-on host for production. Credentials must not go into Git or shell history.

On Render, `TELEGRAM_AUTO_WEBHOOK=1` optionally registers the webhook on startup using `RENDER_EXTERNAL_URL` (only an HTTPS `onrender.com` origin). It requires a numeric private-chat allowlist, a 32–256 character URL-safe webhook secret, Claude credentials and the app token. It will not replace a webhook pointing at a different service. Registration failures are logged without credentials and do not disable the dashboard.

## DocFlow 2.2 — Contract review & approval / Аудит договорів і погодження

### Українською
- Вкладка **Аудит договору**: текст або незашифрований PDF із текстовим шаром (до 5 МБ, 20 сторінок, аналіз до 100 000 символів). Скани без текстового шару потрібно попередньо OCR-розпізнати. Власний текст/PDF доступний тільки у LIVE; у DEMO готовий договір з трьома ризиками без API.
- Claude повертає валідований звіт із рівнями High / Medium / Low, поясненням та проєктом альтернативного формулювання. Цитати перевіряються локально на відповідність доступному тексту з нормалізацією пробілів; відсутні умови позначаються без вигаданих цитат. Це попередній скринінг, не юридична консультація. Звіт не зберігає сирий текст у SQLite.
- Кнопки **Погодити на оплату** та **Відхилити (Претензія)** у картці рахунку/накладної та приватному Telegram. Внутрішнє рішення записується у воронку та журнал. Погодження з зауваженнями заблоковане; фінальне рішення не можна перезаписати звичайним переміщенням у воронці — виправлений документ обробляється окремо. Відхилені документи блокуються для LIVE-вебхуків. Переказ коштів не здійснюється.
- Чернетка претензії складається детерміновано з реквізитів і фактичних зауважень аудиту, включно з потенційною переплатою. Її видно у веб-панелі з кнопкою копіювання, а Telegram надсилає текст у той самий авторизований приватний чат. Лист не надсилається постачальнику автоматично.
- Погодження DEMO зберігається лише у вкладці браузера. LIVE-статус зберігається в наявній таблиці workflow SQLite; міграції не видаляють документи.
- Для Telegram webhook потрібні обидва типи оновлень `message` та `callback_query`; при `TELEGRAM_AUTO_WEBHOOK=1` Render реєструє їх автоматично. Не запускайте polling паралельно.

### English
- Contract screening: upload a text-layer PDF or paste text. DEMO uses a fixed three-risk fixture without API usage. LIVE returns schema-validated potential risks, severity, source-matched quotations and suggested discussion drafts; quotations are verified against extracted text, allowing whitespace differences. Missing clauses are explicitly marked. No legal opinion, guarantee, or automatic edits/signature. Scanned-only PDFs need OCR first.
- Invoice/delivery-note review: private Telegram inline actions and web controls use a shared approval service. An audit warning blocks approval, rejection blocks LIVE export, final decisions are idempotent and audited; corrected documents are separate records. Approval is an internal workflow label, not a payment. Supplier complaint drafts are generated from existing warnings and never sent to suppliers automatically.
- Existing document intake, vendor registry, reference price audit, comparisons, export and integrations are retained.

| Endpoint | Purpose |
| --- | --- |
| GET /api/contract-demo | Example contract |
| POST /api/audit-contract | JSON with mode + text or filename/file_base64 (LIVE) |
| POST /api/decision | JSON with mode, doc_id, decision: approve/reject |
| GET /api/complaint/{id}?mode=live | Draft for a rejected LIVE document |

LIVE endpoints require X-App-Token; demo decisions are simulations. Test suite: `python -m pytest -q` (74 tests, including existing 64). External Claude and Telegram calls are mocked in automated tests; verify a fresh LIVE document after deployment. Render free SQLite remains ephemeral; production needs durable storage and access roles.
