"""The workflow owns one orchestrator turn: admission, invocation, gate readiness and abandoned-turn shutdown."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.conversation import Conversation
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.workflow import Workflow

from fakes import FakeRuntime


class ScriptedTurn(FakeRuntime):
    """Orchestrator double that returns or raises one scripted result and counts stop requests."""

    def __init__(self, result: AgentOutcome | BaseException, outstanding: list[dict] | None = None) -> None:
        """Script one turn.

        :param result: Outcome to return, or failure to raise, from the orchestrator.
        :param outstanding: Uncollected delegate tasks reported after the turn.
        """
        super().__init__([])
        self.result, self.pending, self.stops = result, list(outstanding or []), 0

    async def run(self, conversation: Conversation) -> AgentOutcome:
        """Return or raise the scripted result.

        :param conversation: Admitted orchestrator conversation.
        :returns: Scripted outcome.
        :raises self.result: The scripted failure.
        """
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result

    @asynccontextmanager
    async def conversation(self, prompt: str, workflow: str) -> AsyncIterator[Conversation]:
        """Admit the prompt unchanged.

        :param prompt: Iteration input.
        :param workflow: Phase identity.
        :yields: Orchestrator conversation.
        """
        yield Conversation(workflow, prompt)

    async def stop_work(self) -> None:
        """Count a request to stop delegated work."""
        self.stops += 1

    def outstanding(self) -> list[dict]:
        """Report the scripted uncollected tasks.

        :returns: Uncollected task statuses.
        """
        return self.pending


@pytest.mark.parametrize("failure", [RuntimeError("model failed"), asyncio.CancelledError()])
def test_invoke_stops_delegated_work_when_turn_is_abandoned(failure: BaseException) -> None:
    """A failed or cancelled turn stops delegated work before the failure reaches the loop.

    :param failure: Error raised by the orchestrator.
    """
    turn = ScriptedTurn(failure)
    with pytest.raises(type(failure)):
        asyncio.run(turn.workflow.invoke("Work", workflow="main"))
    assert turn.stops == 1


def test_invoke_leaves_delegated_work_running_after_completed_turn() -> None:
    """A completed turn leaves background delegates for the orchestrator to collect next iteration."""
    turn = ScriptedTurn(AgentOutcome(completed=True, final_output="done"))
    assert asyncio.run(turn.workflow.invoke("Work", workflow="main")).final_output == "done"
    assert turn.stops == 0


def test_run_withholds_gates_while_delegate_results_are_uncollected() -> None:
    """An outstanding delegate result turns a completed turn into a collection request."""
    turn = ScriptedTurn(AgentOutcome(completed=True, final_output="done"), [{"id": "t1", "status": "completed"}])
    outcome = asyncio.run(turn.workflow.run("Work", workflow="main"))
    assert not outcome.completed and '"id": "t1"' in outcome.final_output


@pytest.mark.parametrize("name", ["run", "judge", "__aenter__", "__aexit__", "workflow", "stop_work", "resources"])
def test_runtime_has_no_workflow_entry_points(drop_in_dir: Path, assemble: Callable[..., Scaffold], name: str) -> None:
    """The SDK runtime admits conversations; the scaffold and workflow own run scope, turns and reviews.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    :param name: Entry point that moved out of the runtime.
    """
    scaffold = assemble(drop_in_dir)
    assert not hasattr(scaffold.runtime, name)
    assert isinstance(scaffold.workflow, Workflow) and scaffold.workflow.reviewer is scaffold.reviewer
