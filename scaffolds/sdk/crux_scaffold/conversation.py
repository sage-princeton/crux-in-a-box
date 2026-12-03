"""Identify the conversation admitted for execution by the workflow or task coordinator."""

from dataclasses import dataclass

from crux_scaffold.delegate_mailboxes import DelegateMailbox


@dataclass(frozen=True)
class Conversation:
    """Carry a conversation identity, admitted input and optional task-bound inbox.

    A missing identity requests an isolated, transient conversation. A missing prompt
    continues a previously admitted workflow prompt without appending it again.
    """

    id: str | None
    prompt: str | None
    mailbox: DelegateMailbox | None = None
    resuming: bool = False

    def input_for(self, *, has_history: bool) -> str | None:
        """Recover the assignment when its first execution stopped before admission.

        :param has_history: Whether the backend already accepted the original input.
        :returns: Input for this invocation, including an unaccepted assignment on resume.
        """
        if self.resuming and not has_history and self.mailbox is not None:
            brief = self.mailbox.store.get(self.mailbox.task_id).brief
            return "\n\n".join(part for part in (brief, self.prompt) if part)
        return self.prompt
