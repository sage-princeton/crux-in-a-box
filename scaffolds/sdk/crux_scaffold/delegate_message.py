"""Define individual exchanges between the orchestrator and a named delegate.

Messages carry questions, progress and instructions for an existing task. Task
lifecycle and results belong to ``DelegateTaskRecord``; persistence and delivery
receipts belong to the mailbox store. Creating a message does not send it,
start model inference or interrupt either participant.
"""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from uuid6 import uuid7

MessageKind = Literal["steer", "request_progress", "question", "progress"]
Recipient = Literal["pi", "delegate"]


class DelegateMessage(BaseModel):
    """Represent one queued exchange associated with a delegate task.

    One task can have many messages, joined through ``task_id``. The same
    ``delegate`` name identifies the worker on both directions of that exchange.
    Normally, ``steer`` and ``request_progress`` go to the delegate, while
    ``question`` and ``progress`` go to ``pi`` (the orchestrator).

    The model validates field types. The mailbox checks that the task exists,
    rejects blank text and validates that a reply references a question from
    the same task. A reply resolves that question in the task summary; a
    progress message does not mark the task complete.

    Field reassignment is forbidden. Unknown metadata is retained when reading
    and serializing legacy records; nested metadata is not deeply frozen.
    Use ``model_dump(mode="json")`` for a JSON-compatible dictionary or
    ``model_dump_json()`` for an encoded JSON string.

    :ivar id: Stable message identifier, defaulting to a UUIDv7 encoded as 32
        lowercase hexadecimal characters. Supplied IDs are retained on reload.
    :ivar task_id: Owning task's ID, distinct from the native agent conversation ID.
    :ivar delegate: Configured worker name, regardless of which participant sends the message.
    :ivar recipient: Routing role: ``pi`` for the orchestrator or ``delegate`` for the worker.
    :ivar kind: Purpose of the message: ``steer``, ``request_progress``, ``question`` or ``progress``.
    :ivar text: Message body containing instructions, a question, an answer or a progress report.
    :ivar reply_to: Question message ID being answered, or None for an uncorrelated message.
    :ivar created_at: ISO 8601 timestamp, defaulting to the current UTC time.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str = Field(default_factory=lambda: uuid7().hex)
    task_id: str
    delegate: str
    recipient: Recipient
    kind: MessageKind
    text: str
    reply_to: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
