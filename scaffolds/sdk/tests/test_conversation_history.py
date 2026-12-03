"""Verify SDK session replay across a failed inbox acknowledgement."""

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from agents import SQLiteSession

from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.openai_agents_sdk.conversation_history import ConversationHistory


def test_reopen_after_failed_receipt_preserves_each_message_once(tmp_path: Path) -> None:
    """Recover a durable handoff even when more mail arrived before the retry.

    :param tmp_path: Isolated mailbox and SDK session database directory.
    """
    boxes = DelegateMailboxes(tmp_path / "mail.sqlite")
    task = boxes.start("research_assistant", "Check the sources")
    first = boxes.send(task.id, "Read the appendix")
    database = tmp_path / "sessions.sqlite"
    session = SQLiteSession(task.id, database)
    history = ConversationHistory(session)
    inbox = boxes.delegate(task.id).inbox
    with patch.object(boxes, "delivered", side_effect=OSError("receipt")), pytest.raises(OSError, match="receipt"):
        asyncio.run(history.admit_mail(inbox))
    second = boxes.send(task.id, "Check the references")
    reopened = ConversationHistory(SQLiteSession(task.id, database))

    delivered = asyncio.run(reopened.admit_mail(inbox))

    assert len(delivered) == 2
    items = asyncio.run(reopened.session.get_items())
    assert len(items) == 2
    assert json.dumps(items).count(first.id) == json.dumps(items).count(second.id) == 1
    assert boxes.pending("delegate", task.id) == []


def test_inbox_receipts_are_scoped_to_recipient_and_task(tmp_path: Path) -> None:
    """Ignore receipts for other tasks or the opposite direction.

    :param tmp_path: Isolated mailbox database directory.
    """
    boxes = DelegateMailboxes(tmp_path / "mail.sqlite")
    first = boxes.start("editor", "Copy edit")
    other = boxes.start("reviewer", "Review")
    own = boxes.send(first.id, "Go ahead")
    foreign = boxes.send(other.id, "Wait")
    question = boxes.delegate(first.id).ask_pi("Which file?")
    inbox = boxes.delegate(first.id).inbox

    inbox.acknowledge([own.id, foreign.id, question.id])

    assert inbox.pending() == []
    assert boxes.pending("delegate", other.id) == [foreign]
    assert boxes.pending("pi") == [question]
