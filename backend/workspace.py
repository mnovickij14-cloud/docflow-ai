"""Document-oriented CRM workflow; never changes the extracted source document."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4
from pydantic import Field, model_validator

from .models import StrictModel
from .storage import connection

Stage = Literal["new", "review", "approved", "archived"]
STAGES = {"new": "Вхідні", "review": "На перевірці", "approved": "Перевірено", "archived": "Архів", "payment_approved": "Погоджено на оплату", "rejected": "Відхилено"}


class WorkspaceAction(StrictModel):
    mode: Literal["demo", "live"] = "live"
    action: Literal["stage", "note", "task_create", "task_toggle"]
    doc_id: str = Field(min_length=1, max_length=100)
    stage: Stage | None = None
    text: str | None = Field(default=None, min_length=1, max_length=1000)
    due_date: date | None = None
    task_id: str | None = Field(default=None, max_length=100)
    done: bool | None = None

    @model_validator(mode="after")
    def relevant_fields(self):
        required = {
            "stage": {"stage"},
            "note": {"text"},
            "task_create": {"text", "due_date"},
            "task_toggle": {"task_id", "done"},
        }[self.action]
        fields = {"stage", "text", "due_date", "task_id", "done"}
        supplied = {k for k in fields if getattr(self, k) is not None}
        if supplied != required:
            raise ValueError("Invalid action fields")
        return self


class WorkspaceError(Exception):
    pass


def init_schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS workflow (
            doc_id TEXT PRIMARY KEY, stage TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workflow_tasks (
            id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, title TEXT NOT NULL,
            due_date TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workflow_activity (
            id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, kind TEXT NOT NULL,
            text TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS workflow_tasks_doc ON workflow_tasks(doc_id);
        CREATE INDEX IF NOT EXISTS workflow_activity_doc ON workflow_activity(doc_id, created_at);
    """)


def now():
    return datetime.now(timezone.utc).isoformat()


def demo_snapshot():
    today = date.today()
    return {
        "stages": {"df-001": "review", "df-002": "approved", "df-003": "new"},
        "tasks": [
            {"id": "demo-task-1", "doc_id": "df-003", "title": "Уточнити розбіжність 500 грн у рахунку", "due_date": today.isoformat(), "done": False},
            {"id": "demo-task-2", "doc_id": "df-001", "title": "Підтвердити умови доставки", "due_date": (today + timedelta(days=2)).isoformat(), "done": False},
        ],
        "activity": [
            {"id": "demo-log-1", "doc_id": "df-002", "kind": "stage", "text": "Перевірено", "created_at": now()},
            {"id": "demo-log-2", "doc_id": "df-003", "kind": "note", "text": "Потрібно отримати уточнений рахунок від постачальника.", "created_at": now()},
        ],
    }


def snapshot(mode):
    if mode == "demo":
        return demo_snapshot()
    with connection() as db:
        stages = {r["doc_id"]: r["stage"] for r in db.execute(
            "SELECT w.* FROM workflow w JOIN documents d ON d.id=w.doc_id WHERE d.mode='live'")}
        tasks = [dict(r) for r in db.execute(
            """SELECT t.* FROM workflow_tasks t JOIN documents d ON d.id=t.doc_id
               WHERE d.mode='live' ORDER BY t.done, t.due_date, t.id""")]
        for t in tasks:
            t["done"] = bool(t["done"])
        activity = [dict(r) for r in db.execute(
            """SELECT a.* FROM workflow_activity a JOIN documents d ON d.id=a.doc_id
               WHERE d.mode='live' ORDER BY a.created_at DESC LIMIT 1000""")]
    return {"stages": stages, "tasks": tasks, "activity": activity}


def append_activity(db, doc_id, kind, text):
    db.execute("INSERT INTO workflow_activity VALUES (?,?,?,?,?)", (uuid4().hex, doc_id, kind, text, now()))


def apply(action: WorkspaceAction):
    if action.mode != "live":
        raise WorkspaceError("Демо-зміни зберігаються лише у вкладці браузера.")
    with connection() as db:
        # Serialize validation and writes (including limits) across requests.
        db.execute("BEGIN IMMEDIATE")
        doc_id = action.doc_id
        if not db.execute("SELECT 1 FROM documents WHERE id=? AND mode='live'", (doc_id,)).fetchone():
            raise LookupError("Документ не знайдено.")
        if action.action == "stage":
            existing = db.execute("SELECT stage FROM workflow WHERE doc_id=?", (doc_id,)).fetchone()
            old = existing["stage"] if existing else "new"
            if old in ("payment_approved", "rejected"):
                raise WorkspaceError("Рішення вже зафіксовано; повторно обробіть виправлений документ.")
            if old != action.stage:
                db.execute("INSERT INTO workflow VALUES (?,?,?) ON CONFLICT(doc_id) DO UPDATE SET stage=excluded.stage,updated_at=excluded.updated_at",
                           (doc_id, action.stage, now()))
                append_activity(db, doc_id, "stage", f"{STAGES[old]} → {STAGES[action.stage]}")
        elif action.action == "note":
            append_activity(db, doc_id, "note", action.text)
        elif action.action == "task_create":
            if db.execute("SELECT COUNT(*) FROM workflow_tasks WHERE doc_id=?", (doc_id,)).fetchone()[0] >= 100:
                raise WorkspaceError("До 100 задач на документ.")
            db.execute("INSERT INTO workflow_tasks VALUES (?,?,?,?,?,?)",
                       (uuid4().hex, doc_id, action.text, action.due_date.isoformat(), 0, now()))
            append_activity(db, doc_id, "task", f"Створено задачу: {action.text}")
        else:
            task = db.execute("SELECT * FROM workflow_tasks WHERE id=? AND doc_id=?", (action.task_id, doc_id)).fetchone()
            if not task:
                raise LookupError("Задачу не знайдено.")
            if bool(task["done"]) != action.done:
                db.execute("UPDATE workflow_tasks SET done=? WHERE id=?", (int(action.done), task["id"]))
                append_activity(db, doc_id, "task", ("Виконано: " if action.done else "Відновлено: ") + task["title"])
    return snapshot("live")
