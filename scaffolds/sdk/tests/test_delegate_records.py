"""Check typed mailbox records against existing persisted and tool-visible shapes."""

import json
import sqlite3
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest
from pydantic import ValidationError

from crux_scaffold.delegate_event import DelegateEvent
from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskChanges, DelegateTaskRecord


@pytest.mark.parametrize(
    "record",
    [
        DelegateTaskRecord(name="worker", brief="Inspect results"),
        DelegateMessage(task_id="task-1", delegate="worker", recipient="pi", kind="question", text="Which baseline?"),
        DelegateEvent(kind="sent", data={}),
    ],
)
def test_generated_record_id_is_uuid7_hex(record: DelegateTaskRecord | DelegateMessage | DelegateEvent) -> None:
    """Generate UUIDv7 identifiers using the existing lowercase hexadecimal string format.

    :param record: Newly constructed task, message or event with its default ID.
    """
    identifier = UUID(hex=record.id)
    assert identifier.version == 7
    assert record.id == identifier.hex


def test_message_round_trip_preserves_existing_fields() -> None:
    """Keep stored message identities, routing, timestamps and extra metadata intact."""
    payload = {
        "id": "message-1",
        "task_id": "task-1",
        "delegate": "researcher",
        "recipient": "pi",
        "kind": "question",
        "text": "Which baseline?",
        "reply_to": None,
        "created_at": "2026-12-01T15:00:00+00:00",
        "source": "legacy-worker",
    }
    message = DelegateMessage.model_validate_json(json.dumps(payload))
    assert message.text == "Which baseline?"
    assert message.reply_to is None
    assert message.model_dump(mode="json") == payload


@pytest.mark.parametrize("changes", [{"kind": "invalid"}, {"recipient": "invalid"}, {"text": 42}])
def test_message_rejects_invalid_fields(changes: dict[str, str | int]) -> None:
    """Reject invalid routing, message kinds and text at construction.

    :param changes: Invalid field values supplied to a valid message shape.
    """
    payload = {"task_id": "task-1", "delegate": "worker", "recipient": "pi", "kind": "question", "text": "Why?"}
    with pytest.raises(ValidationError):
        DelegateMessage.model_validate(payload | changes)


def test_task_updates_validate_without_mutating_the_previous_record() -> None:
    """Keep earlier task snapshots intact and reject invalid lifecycle values."""
    original = DelegateTaskRecord(name="worker", brief="Inspect the results")
    completed = original.with_changes(status="completed", result="done")
    assert original.status == "running"
    assert original.result is None
    assert completed.id == original.id
    assert completed.status == "completed"
    assert completed.result == "done"
    with pytest.raises(ValidationError):
        original.with_changes(**cast(DelegateTaskChanges, {"status": "invalid"}))


def test_store_returns_typed_records_from_sql_columns(tmp_path: Path) -> None:
    """Reopen typed records with core fields stored directly in SQL columns.

    :param tmp_path: Temporary directory for mailbox persistence.
    """
    path = tmp_path / "delegates.sqlite"
    store = DelegateMailboxes(path)
    task = store.start("worker", "Inspect the results")
    question = store.delegate(task.id).ask_pi("Which baseline?")
    reopened = DelegateMailboxes(path)
    assert reopened.get(task.id) == task
    assert reopened.pending("pi") == [question]
    assert reopened.summary()[0].questions == [question]
    with sqlite3.connect(path) as db:
        task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        assert {"brief", "status", "collected", "result", "conversation_id"} <= task_columns
        assert "data" not in task_columns
        assert [row[1] for row in db.execute("PRAGMA table_info(events)")] == ["id", "kind", "data", "traced"]
        message_columns = {row[1] for row in db.execute("PRAGMA table_info(messages)")}
        assert {"kind", "text", "reply_to", "created_at", "delivered"} <= message_columns
        assert "data" not in message_columns
        assert db.execute("SELECT text, kind FROM messages WHERE id=?", (question.id,)).fetchone() == (
            question.text,
            question.kind,
        )


def test_invalid_task_update_preserves_the_stored_record_and_events(tmp_path: Path) -> None:
    """Roll back rejected changes without replacing task data or adding audit events.

    :param tmp_path: Temporary directory for mailbox persistence.
    """
    store = DelegateMailboxes(tmp_path / "delegates.sqlite")
    task = store.start("worker", "Inspect the results")
    events = store.events()
    with pytest.raises(ValidationError):
        store.update(task.id, **cast(DelegateTaskChanges, {"status": "invalid"}))
    assert store.get(task.id) == task
    assert store.events() == events


def test_task_reads_preserve_legacy_metadata_on_update(tmp_path: Path) -> None:
    """Keep the legacy JSON shape and extra metadata when updating a typed task.

    :param tmp_path: Temporary directory for mailbox persistence.
    """
    payload = {
        "id": "old-task",
        "name": "worker",
        "brief": "Inspect the results",
        "status": "interrupted",
        "started_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:01:00+00:00",
        "collected": False,
        "result": "Partial results",
        "conversation_id": "native-thread",
        "usage": {"input_tokens": 100},
        "checkpoint": {"path": "results.json"},
    }
    path = tmp_path / "delegates.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, name TEXT, data TEXT)")
        db.execute("INSERT INTO tasks VALUES (?, ?, ?)", (payload["id"], payload["name"], json.dumps(payload)))
    store = DelegateMailboxes(path)
    assert store.get("old-task").model_dump(mode="json") == payload
    updated = store.update("old-task", status="running", result=None)
    saved = updated.model_dump(mode="json")
    assert saved["checkpoint"] == payload["checkpoint"]
    assert updated.conversation_id == "native-thread"
    assert updated.usage == {"input_tokens": 100}
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT status, conversation_id, extra_json FROM tasks").fetchone() == (
            "running",
            "native-thread",
            json.dumps({"checkpoint": payload["checkpoint"]}),
        )


def test_event_snapshot_is_independent_of_subsequent_usage_changes() -> None:
    """Keep the event's JSON audit data stable after its source record changes."""
    task = DelegateTaskRecord(name="worker", brief="Inspect the results", usage={"input_tokens": 100})
    event = DelegateEvent.create("started", task)
    task.usage["input_tokens"] = 200
    assert event.data["usage"] == {"input_tokens": 100}
    assert event.data["id"] == task.id
    assert isinstance(event.data["at"], str)
