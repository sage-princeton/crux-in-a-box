"""Phase gates: checks the loop runs between iterations to decide whether a phase is done and, if not, what to
prompt next. Deterministic gates run a command; judgment gates ask an isolated model the agent cannot author."""

from __future__ import annotations

import asyncio
import re
from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator

from crux_scaffold.components import Component, CountLimit, Options, Registry, count_limit
from crux_scaffold.errors import ToolError
from crux_scaffold.tools import Tool, validate_review_tools
from crux_scaffold.workspace import ReviewWorkspace, RunContext

if TYPE_CHECKING:
    from crux_scaffold.drop_in import DropInDirectory
    from crux_scaffold.openai_agents_sdk.verdict import Verdict

MAX_FEEDBACK_CHARS = 4_000


class GateResult(BaseModel):
    """A gate's verdict. `feedback` goes into the continue prompt when the gate fails, and `next_prompt`, when
    set, replaces the continue prompt."""

    gate: str
    passed: bool
    feedback: str
    next_prompt: str | None = None


class GateReviewer(Protocol):
    """Evaluate one isolated review through the run's configured provider."""

    async def judge(
        self,
        name: str,
        rubric: str,
        evidence: str,
        *,
        tools: list[str],
        max_turns: int | None,
        review_workspace: ReviewWorkspace | None = None,
        model: str | None = None,
    ) -> Verdict:
        """Return a structured judgment for one reviewer assignment.

        :param name: Gate identity.
        :param rubric: Evaluation criteria.
        :param evidence: Material to evaluate.
        :param tools: Ordered tool grants.
        :param max_turns: Reviewer turn limit.
        :param review_workspace: Isolated artifact snapshot for blind review.
        :param model: Optional panel member model.
        :returns: Verdict for this assignment.
        """
        ...


@dataclass
class GateContext:
    """What a gate sees: the run, the drop-in, where the loop is, and the orchestrator's last output."""

    run: RunContext
    drop_in: DropInDirectory
    reviewer: GateReviewer
    phase: str
    iteration: int
    last_output: str


class Gate(Component):
    """A check the loop runs after each iteration to decide whether the phase is done. Its definition comes from
    the drop-in, never from files the agents can edit, so the agents cannot author their own verdict."""

    # docstr-coverage:excused `TODO(AE-392): document check.`
    async def check(self, ctx: GateContext) -> GateResult:
        result = await self.evaluate(ctx)
        # "evaluator" is a Langfuse observation type, not part of a formal or versioned spec yet (AE-247).
        ctx.run.telemetry.record(
            f"gate:{self.name}", "evaluator", {"phase": ctx.phase, "iteration": ctx.iteration}, result.model_dump()
        )
        return result

    @property
    def tools(self) -> list[str]:
        """Scaffold tools this gate's checks call; the scaffold builds them along with the agents' tools."""
        return []

    def validate_tools(self, tools: Mapping[str, Tool]) -> None:  # noqa: DOC101, DOC103  # TODO(AE-392)
        """Validate the gate's tool policy during assembly, before any model call."""

    @abstractmethod
    # docstr-coverage:excused `TODO(AE-392): document evaluate.`
    async def evaluate(self, ctx: GateContext) -> GateResult: ...


GATES: Registry[Gate] = Registry("gate")


# docstr-coverage:excused `TODO(AE-392): document CommandGateOptions.`
class CommandGateOptions(Options):
    command: str
    timeout_seconds: float = 600


@GATES.register
class CommandGate(Gate):
    """Passes when the command exits 0 in the workspace; its output is the feedback."""

    type_name = "command"
    Options = CommandGateOptions

    # docstr-coverage:excused `TODO(AE-392): document evaluate.`
    async def evaluate(self, ctx: GateContext) -> GateResult:
        output = ctx.run.workspace.run_shell(self.options.command, self.options.timeout_seconds)  # type: ignore[attr-defined]  # TODO(AE-394)
        return GateResult(
            gate=self.name,
            passed=output.startswith("exit_code=0\n"),
            feedback=f"$ {self.options.command}\n{output[-MAX_FEEDBACK_CHARS:]}",  # type: ignore[attr-defined]  # TODO(AE-394)
        )


# docstr-coverage:excused `TODO(AE-392): document JudgeOptions.`
class JudgeOptions(Options):
    rubric: str
    inspect: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=lambda: ["read_file", "list_files"])
    max_turns: CountLimit = 20
    blind: StrictBool = False
    artifacts: dict[str, str] = Field(default_factory=dict)
    # A judge panel: each model reviews independently through the run's provider and a majority must pass.
    # Empty means one judge on the run's model.
    models: list[str] = Field(default_factory=list)

    @field_validator("models")
    @classmethod
    # docstr-coverage:excused `TODO(AE-392): document distinct_models.`
    def distinct_models(cls, models: list[str]) -> list[str]:
        if any(not model.strip() for model in models) or len(set(models)) != len(models):
            raise ValueError("models must be distinct, non-empty model names")
        return models

    @model_validator(mode="after")
    # docstr-coverage:excused `TODO(AE-392): document evidence_policy.`
    def evidence_policy(self):  # type: ignore[no-untyped-def]  # TODO(AE-393)
        if self.blind and (self.inspect or not self.artifacts):
            raise ValueError("blind review requires artifacts and cannot use inspect")
        if not self.blind and self.artifacts:
            raise ValueError("artifacts requires blind = true")
        for alias, source in self.artifacts.items():
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", alias):
                raise ValueError("artifact aliases must be simple filenames")
            if not source or PurePosixPath(source).is_absolute() or ".." in PurePosixPath(source).parts:
                raise ValueError("artifact sources must be relative workspace file paths")
        return self


@GATES.register
class LlmJudgeGate(Gate):
    """An isolated judge agent scores the iteration against a rubric file. It starts from the orchestrator's final
    output and the workspace files listed in `inspect`, and verifies the work with its `tools` (read-only by
    default; add a `command` tool to let it run checks). Blind mode uses only aliased submission snapshots and
    restricted reader tools. It may also write the next prompt."""

    type_name = "llm_judge"
    Options = JudgeOptions

    @property
    # docstr-coverage:excused `TODO(AE-392): document tools.`
    def tools(self) -> list[str]:
        return list(self.options.tools)  # type: ignore[attr-defined]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document validate_tools.`
    def validate_tools(self, tools: Mapping[str, Tool]) -> None:
        if self.options.blind:  # type: ignore[attr-defined]  # TODO(AE-394)
            validate_review_tools([tools[name] for name in self.tools])

    # docstr-coverage:excused `TODO(AE-392): document evaluate.`
    async def evaluate(self, ctx: GateContext) -> GateResult:
        if self.options.blind:  # type: ignore[attr-defined]  # TODO(AE-394)
            try:
                workspace = ReviewWorkspace.snapshot(ctx.run.workspace, self.options.artifacts)  # type: ignore[attr-defined]  # TODO(AE-394)
            except ToolError as exc:
                return GateResult(gate=self.name, passed=False, feedback=str(exc))
            verdict, _ = await self.review(ctx, ctx.drop_in.read(self.options.rubric), self.evidence(ctx), workspace)  # type: ignore[attr-defined]  # TODO(AE-394)
            return GateResult(gate=self.name, **verdict)
        verdict, _ = await self.review(ctx, ctx.drop_in.read(self.options.rubric), self.evidence(ctx))  # type: ignore[attr-defined]  # TODO(AE-394)
        return GateResult(gate=self.name, **verdict)

    async def review(  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        self, ctx: GateContext, rubric: str, evidence: str, review_workspace: ReviewWorkspace | None = None
    ) -> tuple[dict, list[dict]]:
        """A verdict's fields (passed, feedback, next_prompt) from one judge on the run's model, or with `models` a
        panel's combined verdict and one record per reviewer."""
        options = {"tools": self.tools, "max_turns": count_limit(self.options.max_turns)}  # type: ignore[attr-defined]  # TODO(AE-394)
        if review_workspace is not None:
            options["review_workspace"] = review_workspace  # type: ignore[assignment]  # TODO(AE-394)
        if not self.options.models:  # type: ignore[attr-defined]  # TODO(AE-394)
            return (await ctx.reviewer.judge(self.name, rubric, evidence, **options)).model_dump(), []  # type: ignore[arg-type]  # TODO(AE-394)
        return await judge_panel(ctx.reviewer, self.name, rubric, evidence, self.options.models, **options)  # type: ignore[attr-defined]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document evidence.`
    def evidence(self, ctx: GateContext) -> str:
        if self.options.blind:  # type: ignore[attr-defined]  # TODO(AE-394)
            return "Available submission artifacts:\n" + "\n".join(
                f"- {name}"
                for name in sorted(self.options.artifacts)  # type: ignore[attr-defined]  # TODO(AE-394)
            )
        parts = [f"# Phase `{ctx.phase}`, iteration {ctx.iteration}: the agent's final output\n\n{ctx.last_output}"]
        for rel in self.options.inspect:  # type: ignore[attr-defined]  # TODO(AE-394)
            try:
                content = ctx.run.workspace.read_file(rel)
            except ValueError:
                content = "(missing)"
            parts.append(f"# Workspace file `{rel}`\n\n{content}")
        return "\n\n".join(parts)


async def judge_panel(  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC201, DOC501, DOC503  # TODO(AE-392, AE-393)
    reviewer: GateReviewer, name: str, rubric: str, evidence: str, models: list[str], **options
) -> tuple[dict, list[dict]]:
    """Ask each model for an independent verdict on the same evidence; the panel passes when a majority passes.

    The feedback carries every review in full, numbered rather than named, and states the count. A reviewer whose
    call fails counts against acceptance; if every reviewer fails, the first error is raised, as for one judge.
    Each record names its reviewer's model and whether it completed."""
    results = await asyncio.gather(
        *(reviewer.judge(name, rubric, evidence, model=model, **options) for model in models), return_exceptions=True
    )
    errors = [result for result in results if isinstance(result, BaseException)]
    if any(not isinstance(error, Exception) for error in errors):
        raise next(error for error in errors if not isinstance(error, Exception))  # cancellation is not a review
    if len(errors) == len(models):
        raise errors[0]
    records, sections = [], []
    for number, (model, result) in enumerate(zip(models, results, strict=True), 1):
        if isinstance(result, Exception):
            record = {"reviewer": number, "model": model, "completed": False, "passed": False}
            stance, text = (
                f"did not complete: {type(result).__name__}",
                "This reviewer failed before reaching a verdict.",
            )
        else:
            record = {"reviewer": number, "model": model, "completed": True, "passed": result.passed}  # type: ignore[union-attr]  # TODO(AE-394)
            stance = "recommends acceptance" if result.passed else "does not recommend acceptance"  # type: ignore[union-attr]  # TODO(AE-394)
            text = result.feedback  # type: ignore[union-attr]  # TODO(AE-394)
        records.append(record)
        sections.append(f"## Reviewer {number} ({stance})\n\n{text}")
    passes, needed = sum(record["passed"] for record in records), len(models) // 2 + 1  # type: ignore[misc]  # TODO(AE-394)
    feedback = (
        f"Panel review: {passes} of {len(models)} reviewers recommend acceptance; {needed} "
        f"{'is' if needed == 1 else 'are'} needed. The reviewers worked independently on the same "
        "submission; each review follows in full.\n\n" + "\n\n".join(sections)
    )
    return {"passed": passes >= needed, "feedback": feedback, "next_prompt": None}, records
