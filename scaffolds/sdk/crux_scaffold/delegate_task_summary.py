"""Add current questions and progress to a persisted delegate task snapshot."""

from pydantic import Field

from crux_scaffold.delegate_message import DelegateMessage
from crux_scaffold.delegate_task_record import DelegateTaskRecord


class DelegateTaskSummary(DelegateTaskRecord):
    """A read projection of task state and its current mailbox messages."""

    questions: list[DelegateMessage] = Field(default_factory=list)
    progress: DelegateMessage | None = None
