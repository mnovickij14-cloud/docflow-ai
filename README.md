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
- **CRM / 1C:** webhook simulation формує реальний JSON-пейлоад і симульований статус 200 або 422 з поясненням. Зовнішніх HTTP-запитів немає.
- **Інтерфейс:** адаптивний світлий B2B-дизайн, огляд, пошук і фільтри, деталі документа, тендер, інтеграції. Локальні CSS/JS замість стороннього Tailwind CDN для уникнення зовнішніх скриптів у сесії роботи з документами.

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
| POST | /api/webhook/{id}?mode=demo | Симуляція передачі |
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

DocFlow AI is an MVP for incoming invoices, delivery notes, quotations, chat orders and contracts. It extracts structured data, flags arithmetic inconsistencies, compares suppliers, exports XLSX, and simulates a CRM/ERP webhook.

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
- **Webhook:** local-only simulation; JSON payload plus simulated HTTP status 200/422. No arbitrary outbound URL.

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
