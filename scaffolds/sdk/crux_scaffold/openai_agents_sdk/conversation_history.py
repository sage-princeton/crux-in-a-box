"""Access original SDK session items and admit durable delegate mail."""

import json

from agents import Session
from agents.items import TResponseInputItem

from crux_scaffold.conversation_inbox import ConversationInbox


class ConversationHistory:
    """Preserve SDK history in its original order and format across executions."""

    def __init__(self, session: Session) -> None:
        """Bind the durable session selected by the configured context strategy.

        :param session: Original SDK session, including any pre-existing items.
        """
        self.session = session

    async def items(self) -> list[TResponseInputItem]:
        """Read original SDK items including tool calls and provider-specific fields.

        :returns: Session items in admission order.
        """
        return await self.session.get_items()

    async def admit_mail(self, inbox: ConversationInbox) -> list[str]:
        """Commit incoming envelopes before acknowledging their scoped inbox.

        :param inbox: Recipient and durable delivery scope for this conversation.
        :returns: Durable envelopes for inclusion in the active model call.
        """
        messages = inbox.pending()
        if not messages:
            return []
        tag = "pi_messages" if inbox.recipient == "delegate" else "delegate_messages"
        pending = {message.id: message.model_dump(mode="json") for message in messages}
        envelopes: list[str] = []
        for item in await self.items():
            content = item.get("content")
            if item.get("role") == "user" and isinstance(content, str):
                matched = _admitted_ids(content, tag, pending)
                if matched:
                    envelopes.append(content)
                    for identifier in matched:
                        del pending[identifier]
        if pending:
            envelope = f"<{tag}>\n{json.dumps(list(pending.values()))}\n</{tag}>"
            await self.session.add_items([{"role": "user", "content": envelope}])
            envelopes.append(envelope)
        inbox.acknowledge([message.id for message in messages])
        return envelopes


def _admitted_ids(content: str, tag: str, pending: dict[str, dict]) -> set[str]:
    """Match complete queued records in an existing mailbox envelope.

    :param content: An original user message, possibly ordinary task text.
    :param tag: Expected envelope tag.
    :param pending: Queued messages indexed by durable identity.
    :returns: IDs already admitted to this session.
    """
    prefix, suffix = f"<{tag}>\n", f"\n</{tag}>"
    if not (content.startswith(prefix) and content.endswith(suffix)):
        return set()
    try:
        records = json.loads(content[len(prefix) : -len(suffix)])
    except ValueError:
        return set()
    if not isinstance(records, list):
        return set()
    return {
        record["id"]
        for record in records
        if isinstance(record, dict) and isinstance(record.get("id"), str) and pending.get(record["id"]) == record
    }
