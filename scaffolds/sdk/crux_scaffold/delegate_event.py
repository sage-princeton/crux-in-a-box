"""Represent durable mailbox events and their serialized audit snapshots."""

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from uuid6 import uuid7

from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskRecord, TaskStatus

EventKind = TaskStatus | Literal["started", "sent", "delivered"]


class DelegateEvent(BaseModel):
    """A stable telemetry receipt carrying an opaque JSON record snapshot."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: uuid7().hex)
    kind: EventKind
    data: dict[str, JsonValue]

    @classmethod
    def create(cls, kind: EventKind, record: DelegateTaskRecord | DelegateMessage) -> Self:
        """Snapshot a task or message without sharing its mutable nested values.

        :param kind: Lifecycle or message event being recorded.
        :param record: Task or message at the event boundary.
        :returns: Event containing the existing JSON-compatible audit shape.
        """
        return cls(kind=kind, data=record.model_dump(mode="json") | {"at": datetime.now(UTC).isoformat()})
