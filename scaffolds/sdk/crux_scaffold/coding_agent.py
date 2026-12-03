"""Run a configured native coding harness on its task's durable conversation."""

from dataclasses import dataclass

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.conversation import Conversation
from crux_scaffold.workspace import RunContext


@dataclass(frozen=True)
class CodingAgent:
    """Bind the native extension point to the scaffold's participant interface."""

    adapter: CodingAgentAdapter
    context: RunContext

    @property
    def delegates(self) -> tuple[()]:
        """Expose native delegation grants.

        :returns: Empty tuple, since the harness owns its internal tools.
        """
        return ()

    async def run(self, conversation: Conversation) -> AgentOutcome:
        """Execute a fresh brief or resume its task-scoped native thread.

        :param conversation: Admitted input and optional native mailbox.
        :returns: Completion and the established coding tool output.
        :raises ValueError: If the native assignment or input cannot be resolved.
        """
        mailbox = conversation.mailbox
        if mailbox is None and conversation.id is not None:
            raise ValueError("A durable native conversation requires its delegate task mailbox")
        stored = conversation.assignment_for(self.adapter.name)
        prompt = conversation.input_for(has_history=bool(stored and stored.conversation_id))
        if prompt is None:
            raise ValueError("A native execution requires an admitted brief or continuation")
        result = await self.adapter.run(prompt, self.context, mailbox=mailbox)
        return AgentOutcome(final_output=result.as_tool_output(), completed=result.completed)
