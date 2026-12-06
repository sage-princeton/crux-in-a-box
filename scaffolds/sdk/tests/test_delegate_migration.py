"""Exercise legacy database upgrades, rollback, ordering and concurrent openers."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from crux_scaffold.delegate_mailboxes import DelegateMailboxes


def legacy_database(path: Path) -> None:
    """Seed the previous writer's schema with task history, mail and trace receipts.

    :param path: SQLite file to create inside the test directory.
    """
    task = {
        "id": "old",
        "name": "worker",
        "brief": "First brief",
        "status": "completed",
        "started_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:01:00+00:00",
        "collected": True,
        "result": "done",
        "conversation_id": "thread-old",
        "usage": {"input_tokens": 100},
        "checkpoint": {"path": "results.json"},
    }
    latest = task | {
        "id": "new",
        "brief": "Next brief",
        "status": "interrupted",
        "collected": False,
        "conversation_id": "thread-new",
        "result": None,
    }
    question = {
        "id": "q",
        "task_id": "new",
        "delegate": "worker",
        "recipient": "pi",
        "kind": "question",
        "text": "Which baseline?",
        "reply_to": None,
        "created_at": task["started_at"],
        "source": "native",
    }
    reply = question | {"id": "reply", "recipient": "delegate", "kind": "steer", "text": "Use v3", "reply_to": "q"}
    progress = question | {"id": "progress", "kind": "progress", "text": "Comparing v3"}
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE tasks (id TEXT PRIMARY KEY, name TEXT, data TEXT);
            CREATE TABLE messages (id TEXT PRIMARY KEY, task_id TEXT, recipient TEXT, data TEXT, delivered TEXT);
            CREATE TABLE events (id TEXT PRIMARY KEY, kind TEXT, data TEXT, traced INTEGER DEFAULT 0);
        """)
        db.executemany(
            "INSERT INTO tasks(rowid, id, name, data) VALUES (?, ?, ?, ?)",
            [(rowid, record["id"], record["name"], json.dumps(record)) for rowid, record in [(4, task), (9, latest)]],
        )
        db.executemany(
            "INSERT INTO messages(rowid, id, task_id, recipient, data, delivered) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (rowid, record["id"], record["task_id"], record["recipient"], json.dumps(record), delivered)
                for rowid, record, delivered in [(3, question, "receipt"), (8, reply, None), (12, progress, None)]
            ],
        )
        db.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?)",
            [("traced", "sent", json.dumps(question), 1), ("pending", "sent", json.dumps(reply), 0)],
        )


def test_upgrade_preserves_history_receipts_and_order(tmp_path: Path) -> None:
    """Upgrade and reopen without changing identities, mail order or acknowledged events.

    :param tmp_path: Temporary directory for a legacy database.
    """
    path = tmp_path / "delegates.sqlite"
    legacy_database(path)
    store = DelegateMailboxes(path)
    assert store.get("old").model_dump()["checkpoint"] == {"path": "results.json"}
    latest = store.latest("worker")
    assert latest is not None and latest.id == "new"
    assert latest.conversation_id == "thread-new"
    assert latest.usage == {"input_tokens": 100}
    assert [message.id for message in store.pending("pi")] == ["progress"]
    assert store.pending("pi")[0].model_dump()["source"] == "native"
    assert [message.id for message in store.pending("delegate", "new")] == ["reply"]
    assert store.summary()[0].questions == []
    assert [event.id for event in store.events()] == ["pending"]
    store.delivered(["q"])
    assert [event.id for event in store.events()] == ["pending"]
    assert DelegateMailboxes(path).summary() == store.summary()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT rowid FROM tasks ORDER BY rowid").fetchall() == [(4,), (9,)]
        assert db.execute("SELECT rowid FROM messages ORDER BY rowid").fetchall() == [(3,), (8,), (12,)]
    store.finish("new", "completed", "done")
    store.collect("new")
    third = store.start("worker", "Third brief")
    assert store.latest("worker") == third


@pytest.mark.parametrize("damage", ["json", "identity", "orphan", "reply", "cross_task_reply"])
def test_invalid_legacy_data_rolls_back_the_entire_upgrade(tmp_path: Path, damage: str) -> None:
    """Preserve every original table and row when validation or referential integrity fails.

    :param tmp_path: Temporary directory for a legacy database.
    :param damage: Invalid legacy value introduced before the upgrade.
    """
    path = tmp_path / "delegates.sqlite"
    legacy_database(path)
    with sqlite3.connect(path) as db:
        if damage == "json":
            db.execute("UPDATE messages SET data='broken' WHERE id='progress'")
        elif damage == "identity":
            db.execute("UPDATE tasks SET name='other' WHERE id='new'")
        else:
            payload = json.loads(db.execute("SELECT data FROM messages WHERE id='reply'").fetchone()[0])
            field = "task_id" if damage in {"orphan", "cross_task_reply"} else "reply_to"
            payload[field] = "old" if damage == "cross_task_reply" else "missing"
            db.execute(
                "UPDATE messages SET data=?, task_id=? WHERE id='reply'", (json.dumps(payload), payload["task_id"])
            )
        before = list(db.iterdump())
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        DelegateMailboxes(path)
    with sqlite3.connect(path) as db:
        assert list(db.iterdump()) == before
        assert db.execute("PRAGMA user_version").fetchone() == (0,)


def test_concurrent_openers_upgrade_once(tmp_path: Path) -> None:
    """Serialize runtime and MCP startup while preserving the same upgraded state.

    :param tmp_path: Temporary directory for a shared legacy database.
    """
    path = tmp_path / "delegates.sqlite"
    legacy_database(path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        stores = list(pool.map(DelegateMailboxes, [path] * 4))
    assert all(store.summary() == stores[0].summary() for store in stores)
    assert all(len(store.events()) == 1 for store in stores)


def test_future_schema_is_rejected_without_changes(tmp_path: Path) -> None:
    """Refuse a database version this binary cannot interpret.

    :param tmp_path: Temporary directory for a future database.
    """
    path = tmp_path / "delegates.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(ValueError, match="version"):
        DelegateMailboxes(path)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (99,)
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []


def test_concurrent_handoffs_emit_one_delivery_receipt(tmp_path: Path) -> None:
    """Acknowledge a shared message once when multiple consumers report handoff.

    :param tmp_path: Temporary directory for a shared database.
    """
    store = DelegateMailboxes(tmp_path / "delegates.sqlite")
    task = store.start("worker", "Inspect results")
    message = store.delegate(task.id).report_progress("Comparing results")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(store.delivered, [[message.id]] * 4))
    assert store.pending("pi") == []
    assert [event.kind for event in store.events()].count("delivered") == 1


@pytest.mark.parametrize(
    "statement",
    ["UPDATE tasks SET status='unknown'", "UPDATE tasks SET collected=2", "UPDATE messages SET task_id='missing'"],
)
def test_sql_rejects_invalid_state(tmp_path: Path, statement: str) -> None:
    """Enforce lifecycle and relationship constraints even for direct SQL writes.

    :param tmp_path: Temporary directory for the database.
    :param statement: Write that must violate a SQL constraint.
    """
    store = DelegateMailboxes(tmp_path / "delegates.sqlite")
    task = store.start("worker", "Inspect results")
    message = store.delegate(task.id).report_progress("Comparing results")
    with sqlite3.connect(store.path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(statement)
    assert store.get(task.id) == task
    assert store.pending("pi") == [message]


def test_caller_survives_recovery_and_native_checkpoint_updates(tmp_path: Path) -> None:
    """Persist the configured caller across coordinator and native MCP writes.

    :param tmp_path: Directory shared by separate mailbox handles.
    """
    path = tmp_path / "delegates.sqlite"
    legacy_database(path)
    store = DelegateMailboxes(path, orchestrator="lead")
    assert store.get("new").caller == "lead"
    task = store.start("reviewer", "Check artifact")
    worker = DelegateMailboxes(path)
    worker.save_native_thread(task.id, "thread-1")
    store.finish(task.id, "interrupted", "stopped")
    worker.save_native_usage(task.id, {"input_tokens": 3})
    saved = store.get(task.id)
    assert (saved.caller, saved.status, saved.conversation_id, saved.usage) == (
        "lead",
        "interrupted",
        "thread-1",
        {"input_tokens": 3},
    )


def test_v1_database_opened_by_mcp_before_orchestrator(tmp_path: Path) -> None:
    """Allow a task-bound process to open old rows before their owner supplies its identity.

    :param tmp_path: Directory for a version-one database.
    """
    path = tmp_path / "delegates.sqlite"
    store = DelegateMailboxes(path)
    task = store.start("worker", "Check artifact")
    store.save_native_thread(task.id, "thread-1")
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE tasks DROP COLUMN caller")
        db.execute("PRAGMA user_version=1")
    assert DelegateMailboxes(path).get(task.id).caller is None
    saved = DelegateMailboxes(path, orchestrator="editor").get(task.id)
    assert (saved.caller, saved.conversation_id) == ("editor", "thread-1")
    assert DelegateMailboxes(path, orchestrator="another").get(task.id) == saved


def test_concurrent_collectors_claim_one_terminal_result(tmp_path: Path) -> None:
    """A running or previously collected result cannot be claimed by another inbox.

    :param tmp_path: Database directory for concurrent readers.
    """
    store = DelegateMailboxes(tmp_path / "delegates.sqlite")
    task = store.start("worker", "Check artifact")
    assert store.collect(task.id) is None
    store.finish(task.id, "completed", "done")
    with ThreadPoolExecutor(max_workers=3) as pool:
        claims = list(pool.map(store.collect, [task.id] * 3))
    assert [claim.result for claim in claims if claim is not None] == ["done"]
