"""Fakes for testing the loop and gates without an agent SDK: a runtime that replays turns and a gate that replays
declared results."""

from typing import Self

from pydantic import BaseModel

from crux_scaffold.components import Component, Options
from crux_scaffold.gates import GATES, Gate, GateContext, GateResult
from crux_scaffold.openai_agents_sdk.base import AgentRuntime, TurnOutcome, Verdict


class FakeRuntime(AgentRuntime):
    """Replays scripted turn outcomes and verdicts; records the prompts and judge requests."""

    type_name = "fake"

    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self, outputs: list[TurnOutcome], verdicts: list[Verdict] | None = None) -> None:  # noqa: DOC101, DOC103  # TODO(AE-397)
        Component.__init__(self, "runtime", Options())
        self.outputs, self.verdicts = list(outputs), list(verdicts or [])
        self.prompts: list[str] = []
        self.judged: list[tuple[str, str, list[str], int, str | None]] = []

    # docstr-coverage:excused `TODO(AE-397): document __aenter__.`
    async def __aenter__(self) -> Self:
        return self

    # docstr-coverage:excused `TODO(AE-397): document __aexit__.`
    async def __aexit__(self, *exc_info: object) -> None:
        return None

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run(self, prompt: str, *, workflow: str) -> TurnOutcome:
        self.prompts.append(prompt)
        return self.outputs.pop(0)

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

    # docstr-coverage:excused `TODO(AE-397): document describe.`
    def describe(self) -> list[str]:
        return []

    @classmethod
    # docstr-coverage:excused `TODO(AE-397): document probe.`
    async def probe(cls, env, prompt: str, telemetry, *, options: Options | None = None) -> str:  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return prompt


# docstr-coverage:excused `TODO(AE-397): document done.`
def done(text: str = "done") -> TurnOutcome:
    return TurnOutcome(final_output=text, completed=True)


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
