"""The scaffold-facing contract for a configured participant."""

from typing import Protocol

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.conversation import Conversation


class Agent(Protocol):
    """Run an admitted conversation using the participant's configured backend."""

    @property
    def delegates(self) -> tuple[str, ...]:
        """Expose the permitted delegate targets in declaration order.

        :returns: Configured delegate names.
        """
        ...

    async def run(self, conversation: Conversation) -> AgentOutcome:
        """Advance the conversation until completion, interruption or a limit.

        :param conversation: Admitted input and durable conversation identity.
        :returns: Completion status and final output.
        """
        ...
