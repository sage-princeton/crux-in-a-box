"""Bind the configured orchestrator, conversation admission and gate dependencies for one run."""

import json
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from crux_scaffold.agent import Agent
from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.conversation import Conversation
from crux_scaffold.gates import GateReviewer


@dataclass(frozen=True)
class Workflow:
    """Run a configured participant with the collaborators needed by workflow extensions."""

    orchestrator: Callable[[], Agent]
    conversation: Callable[[str, str], AbstractAsyncContextManager[Conversation]]
    finish_background: Callable[[AgentOutcome], Awaitable[AgentOutcome]]
    outstanding: Callable[[], list[dict]]
    reviewer: GateReviewer
    stop_work: Callable[[], Awaitable[None]]

    async def invoke(self, prompt: str, *, workflow: str) -> AgentOutcome:
        """Invoke the orchestrator on the admitted conversation and drain legacy coding outputs.

        A failed or cancelled turn stops delegated work before the failure propagates, so a loop that abandons
        a turn, such as a reserve switching to finalization, does not leave that turn's delegates running.

        :param prompt: Iteration prompt selected from the saved state.
        :param workflow: Phase name for admission and tracing.
        :returns: Participant outcome including any background coding reports.
        :raises BaseException: The turn's failure, after delegated work has stopped.
        """
        try:
            async with self.conversation(prompt, workflow) as conversation:
                outcome = await self.orchestrator().run(conversation)
                return await self.finish_background(outcome)
        except BaseException:
            await self.stop_work()
            raise

    async def run(self, prompt: str, *, workflow: str) -> AgentOutcome:
        """Invoke one turn and withhold gates until every delegate result has been collected.

        :param prompt: Iteration prompt.
        :param workflow: Phase name.
        :returns: Incomplete outcome when a delegate result still needs collection.
        """
        outcome = await self.invoke(prompt, workflow=workflow)
        return gate_outcome(outcome, self.outstanding())


def gate_outcome(turn: AgentOutcome, outstanding: list[dict]) -> AgentOutcome:
    """Require collection of every interactive result before evaluating phase gates.

    :param turn: Outcome returned by the orchestrator.
    :param outstanding: Current uncollected assignments.
    :returns: Gate-ready outcome or a continuation requesting collection.
    """
    if not outstanding:
        return turn
    return AgentOutcome(
        completed=False,
        final_output=(
            "Delegate work is outstanding. Read delegate_inbox, answer questions, and collect results "
            "before finishing. Interrupt work explicitly if it should stop.\n" + json.dumps(outstanding)
        ),
    )
