"""Store delegate records in SQL columns and atomically upgrade legacy JSON tables."""

import json
import sqlite3

from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskRecord

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL,
        brief TEXT NOT NULL,
        caller TEXT,
        status TEXT NOT NULL CHECK(status IN ('running', 'interrupted', 'failed', 'completed')),
        started_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        collected INTEGER NOT NULL CHECK(collected IN (0, 1)),
        result TEXT,
        conversation_id TEXT,
        usage_json TEXT NOT NULL,
        extra_json TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY NOT NULL,
        task_id TEXT NOT NULL REFERENCES tasks(id),
        delegate TEXT NOT NULL,
        recipient TEXT NOT NULL CHECK(recipient IN ('pi', 'delegate')),
        kind TEXT NOT NULL CHECK(kind IN ('steer', 'request_progress', 'question', 'progress')),
        text TEXT NOT NULL,
        reply_to TEXT,
        created_at TEXT NOT NULL,
        delivered TEXT,
        extra_json TEXT NOT NULL,
        UNIQUE(task_id, id),
        FOREIGN KEY(task_id, reply_to) REFERENCES messages(task_id, id) DEFERRABLE INITIALLY DEFERRED
    )""",
    """CREATE TABLE IF NOT EXISTS events
        (id TEXT PRIMARY KEY, kind TEXT, data TEXT, traced INTEGER DEFAULT 0)""",
    "CREATE INDEX IF NOT EXISTS tasks_by_name ON tasks(name)",
    "CREATE INDEX IF NOT EXISTS messages_by_task ON messages(task_id)",
    "CREATE INDEX IF NOT EXISTS messages_pending ON messages(recipient, task_id) WHERE delivered IS NULL",
)


def initialize_database(db: sqlite3.Connection) -> None:
    """Create or upgrade the schema inside the caller's transaction, serializing openers.

    :param db: Connection with foreign keys enabled and rollback on failure.
    :raises ValueError: The database uses a version newer than this implementation.
    """
    db.execute("BEGIN IMMEDIATE")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > 2:
        raise ValueError(f"Unsupported delegate database version {version}")
    if version == 2:
        return
    if version == 1:
        db.execute("ALTER TABLE tasks ADD COLUMN caller TEXT")
        db.execute("PRAGMA user_version=2")
        return
    legacy_tasks = any(row[1] == "data" for row in db.execute("PRAGMA table_info(tasks)"))
    legacy_messages = any(row[1] == "data" for row in db.execute("PRAGMA table_info(messages)"))
    if legacy_tasks:
        db.execute("ALTER TABLE tasks RENAME TO legacy_tasks")
    if legacy_messages:
        db.execute("ALTER TABLE messages RENAME TO legacy_messages")
    for statement in _SCHEMA:
        db.execute(statement)
    if legacy_tasks:
        _migrate_tasks(db)
    if legacy_messages:
        _migrate_messages(db)
    db.execute("PRAGMA user_version=2")


def task_from_row(row: sqlite3.Row) -> DelegateTaskRecord:
    """Decode SQL task fields and retain unknown legacy metadata.

    :param row: Complete row from the tasks table.
    :returns: Validated task snapshot.
    """
    fields = dict(row)
    fields["usage"] = json.loads(fields.pop("usage_json"))
    return DelegateTaskRecord.model_validate(json.loads(fields.pop("extra_json")) | fields)


def message_from_row(row: sqlite3.Row) -> DelegateMessage:
    """Decode SQL message fields without exposing the delivery receipt as message content.

    :param row: Complete row from the messages table.
    :returns: Validated message snapshot.
    """
    fields = dict(row)
    fields.pop("delivered")
    return DelegateMessage.model_validate(json.loads(fields.pop("extra_json")) | fields)


def insert_task(db: sqlite3.Connection, task: DelegateTaskRecord, rowid: int | None = None) -> None:
    """Insert a task, preserving its original ordering during a legacy upgrade.

    :param db: Connection owning the write transaction.
    :param task: Validated task snapshot to persist.
    :param rowid: Legacy ordering value, or None to allocate a new one.
    """
    db.execute(
        """INSERT INTO tasks
            (rowid, id, name, brief, caller, status, started_at, updated_at, collected, result,
             conversation_id, usage_json, extra_json)
            VALUES (:rowid, :id, :name, :brief, :caller, :status, :started_at, :updated_at,
                    :collected, :result, :conversation_id, :usage_json, :extra_json)""",
        _task_values(task) | {"rowid": rowid},
    )


def update_task(db: sqlite3.Connection, task: DelegateTaskRecord) -> None:
    """Write mutable task fields without replacing its identity or insertion order.

    :param db: Connection owning the write transaction.
    :param task: Validated task snapshot to persist.
    """
    db.execute(
        """UPDATE tasks SET status=:status, updated_at=:updated_at, collected=:collected,
            result=:result, conversation_id=:conversation_id, usage_json=:usage_json,
            extra_json=:extra_json WHERE id=:id""",
        _task_values(task),
    )


def _task_values(task: DelegateTaskRecord) -> dict[str, object]:
    """Encode SQL parameter values while keeping extensible counters and metadata as JSON.

    :param task: Validated task snapshot.
    :returns: Named SQLite parameter values.
    """
    return task.model_dump() | {"usage_json": json.dumps(task.usage), "extra_json": json.dumps(task.model_extra or {})}


def insert_message(
    db: sqlite3.Connection, message: DelegateMessage, *, rowid: int | None = None, delivered: str | None = None
) -> None:
    """Insert a message, retaining legacy ordering and handoff acknowledgements when supplied.

    :param db: Connection owning the write transaction.
    :param message: Validated message snapshot to persist.
    :param rowid: Legacy ordering value, or None to allocate a new one.
    :param delivered: Existing handoff timestamp, or None for pending mail.
    """
    db.execute(
        """INSERT INTO messages
            (rowid, id, task_id, delegate, recipient, kind, text, reply_to, created_at, delivered, extra_json)
            VALUES (:rowid, :id, :task_id, :delegate, :recipient, :kind, :text,
                    :reply_to, :created_at, :delivered, :extra_json)""",
        message.model_dump()
        | {"rowid": rowid, "delivered": delivered, "extra_json": json.dumps(message.model_extra or {})},
    )


def _migrate_tasks(db: sqlite3.Connection) -> None:
    """Validate and copy legacy tasks before removing their JSON table in the same transaction.

    :param db: Connection owning the schema upgrade transaction.
    :raises ValueError: SQL routing fields disagree with the serialized record.
    """
    for row in db.execute("SELECT rowid AS sequence, * FROM legacy_tasks ORDER BY rowid"):
        task = DelegateTaskRecord.model_validate_json(row["data"])
        if (task.id, task.name) != (row["id"], row["name"]):
            raise ValueError(f"Legacy task identity mismatch: {row['id']}")
        insert_task(db, task, row["sequence"])
    db.execute("DROP TABLE legacy_tasks")


def _migrate_messages(db: sqlite3.Connection) -> None:
    """Copy legacy messages without rewriting audit events or delivery receipts.

    :param db: Connection owning the schema upgrade transaction.
    :raises ValueError: SQL routing fields disagree with the serialized record.
    """
    for row in db.execute("SELECT rowid AS sequence, * FROM legacy_messages ORDER BY rowid"):
        message = DelegateMessage.model_validate_json(row["data"])
        if (message.id, message.task_id, message.recipient) != (row["id"], row["task_id"], row["recipient"]):
            raise ValueError(f"Legacy message identity mismatch: {row['id']}")
        insert_message(db, message, rowid=row["sequence"], delivered=row["delivered"])
    db.execute("DROP TABLE legacy_messages")
