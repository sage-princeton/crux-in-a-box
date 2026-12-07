"""A recipient's view of durable delegate messages and their delivery receipts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from crux_scaffold.delegate_message import DelegateMessage, Recipient

if TYPE_CHECKING:
    from crux_scaffold.delegate_mailboxes import DelegateMailboxes


@dataclass(frozen=True)
class ConversationInbox:
    """Read and acknowledge messages addressed to the PI or to one delegate task."""

    store: DelegateMailboxes
    recipient: Recipient
    task_id: str | None = None

    def __post_init__(self) -> None:
        """Ensure a delegate inbox identifies exactly one task.

        :raises ValueError: If the recipient and task scope disagree.
        """
        if (self.recipient == "delegate") != (self.task_id is not None):
            raise ValueError("A delegate inbox requires a task ID and a PI inbox spans its delegates")

    def pending(self) -> list[DelegateMessage]:
        """Read messages in delivery order.

        :returns: Unacknowledged messages for this recipient.
        """
        return self.store.pending(self.recipient, self.task_id)

    def acknowledge(self, message_ids: list[str]) -> None:
        """Record receipts only for messages addressed to this inbox.

        :param message_ids: IDs durably admitted to the recipient's conversation.
        """
        self.store.delivered(message_ids, recipient=self.recipient, task_id=self.task_id)
