"""Fakes for testing the loop and gates without an agent SDK: a runtime that replays turns and a gate that replays
declared results."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic import BaseModel

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.components import Options
from crux_scaffold.conversation import Conversation
from crux_scaffold.gates import GATES, Gate, GateContext, GateResult
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.workflow import Workflow


class FakeRuntime:
    """Replays scripted turn outcomes and verdicts; records the prompts and judge requests."""

    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self, outputs: list[AgentOutcome], verdicts: list[Verdict] | None = None) -> None:  # noqa: DOC101, DOC103  # TODO(AE-397)
        self.workflow = Workflow(
            lambda: self, self.conversation, self.finish_background, lambda: self.outstanding(), self, self.stop_work
        )
        self.outputs, self.verdicts = list(outputs), list(verdicts or [])
        self.prompts: list[str] = []
        self.judged: list[tuple[str, str, list[str], int, str | None]] = []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run(self, conversation: Conversation) -> AgentOutcome:
        assert conversation.prompt is not None
        self.prompts.append(conversation.prompt)
        return self.outputs.pop(0)

    delegates: tuple[str, ...] = ()

    @asynccontextmanager
    async def conversation(self, prompt: str, workflow: str) -> AsyncIterator[Conversation]:
        """Admit a scripted iteration to the configured workflow.

        :param prompt: Iteration input.
        :param workflow: Phase identity.
        :yields: Conversation passed to the scripted participant.
        """
        yield Conversation(workflow, prompt)

    async def finish_background(self, outcome: AgentOutcome) -> AgentOutcome:
        """Return the scripted turn when the fake has no background work.

        :param outcome: Scripted turn.
        :returns: The unchanged outcome.
        """
        return outcome

    async def stop_work(self) -> None:
        """Accept a stop request when a scripted turn is abandoned."""

    def outstanding(self) -> list[dict]:
        """Supply an empty task set unless a test exercises outstanding work.

        :returns: Uncollected task statuses.
        """
        return []

    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge(  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self,
        name: str,
        rubric: str,
        evidence: str,
        *,
        tools: list[str],
        max_turns: int | None,
        review_workspace=None,
        model: str | None = None,
    ) -> Verdict:
        self.judged.append((rubric, evidence, tools, max_turns, model))  # type: ignore[arg-type]  # TODO(AE-399)
        verdict = self.verdicts.pop(0)
        if isinstance(verdict, BaseException):
            raise verdict
        return verdict


# docstr-coverage:excused `TODO(AE-397): document done.`
def done(text: str = "done") -> AgentOutcome:
    return AgentOutcome(final_output=text, completed=True)


# docstr-coverage:excused `TODO(AE-397): document Scripted.`
class Scripted(BaseModel):
    passed: bool
    feedback: str = ""
    next_prompt: str | None = None


# docstr-coverage:excused `TODO(AE-397): document ScriptedGateOptions.`
class ScriptedGateOptions(Options):
    results: list[Scripted]


@GATES.register
class ScriptedGate(Gate):
    """Returns its declared results in order, repeating the last one."""

    type_name = "scripted"
    Options = ScriptedGateOptions

    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self, name: str, options: ScriptedGateOptions) -> None:  # noqa: DOC101, DOC103  # TODO(AE-397)
        super().__init__(name, options)
        self.remaining = list(options.results)
        self.seen: list[GateContext] = []

    # docstr-coverage:excused `TODO(AE-397): document evaluate.`
    async def evaluate(self, ctx: GateContext) -> GateResult:
        self.seen.append(ctx)
        scripted = self.remaining.pop(0) if len(self.remaining) > 1 else self.remaining[0]
        return GateResult(gate=self.name, **scripted.model_dump())
