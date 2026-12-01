"""Define the messages shared by runtime and native delegate mailboxes."""

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

MessageKind = Literal["steer", "request_progress", "question", "progress"]
Recipient = Literal["pi", "delegate"]


class DelegateMessage(BaseModel):
    """An immutable mailbox message with routing, reply identity and creation time."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str = Field(default_factory=lambda: uuid4().hex)
    task_id: str
    delegate: str
    recipient: Recipient
    kind: MessageKind
    text: str
    reply_to: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
