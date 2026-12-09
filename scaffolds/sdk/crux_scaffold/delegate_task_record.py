"""Represent persisted delegate work independently of execution and storage."""

from datetime import UTC, datetime
from typing import Literal, Self, TypedDict, Unpack

from pydantic import BaseModel, ConfigDict, Field
from uuid6 import uuid7

TaskStatus = Literal["running", "interrupted", "failed", "completed"]


class DelegateTaskChanges(TypedDict, total=False):
    """Fields the runtime or native adapter can update on an existing task."""

    status: TaskStatus
    collected: bool
    result: str | None
    conversation_id: str | None
    usage: dict[str, int]


class DelegateTaskRecord(BaseModel):
    """A durable task snapshot, including native resume and usage checkpoints."""

    # Preserve stored metadata from other versions when rewriting known fields.
    model_config = ConfigDict(extra="allow", frozen=True)

    id: str = Field(default_factory=lambda: uuid7().hex)
    name: str
    brief: str
    caller: str | None = Field(default=None, min_length=1)
    status: TaskStatus = "running"
    started_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    collected: bool = False
    result: str | None = None
    conversation_id: str | None = None
    usage: dict[str, int] = Field(default_factory=dict)

    def with_changes(self, **changes: Unpack[DelegateTaskChanges]) -> Self:
        """Validate changes and return a new snapshot with a fresh update timestamp.

        Invalid field values are rejected by model validation.

        :param **changes: Lifecycle, native conversation or usage fields to replace.
        :returns: Updated record without modifying this snapshot.
        """
        return type(self).model_validate(self.model_dump() | changes | {"updated_at": datetime.now(UTC).isoformat()})
