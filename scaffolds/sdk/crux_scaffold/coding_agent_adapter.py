"""Extend the scaffold with a native coding backend and incremental accounting."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from crux_scaffold.components import Component
from crux_scaffold.config import StandingContextOptions
from crux_scaffold.delegate_mailboxes import DelegateMailbox
from crux_scaffold.usage import TokenUsage
from crux_scaffold.workspace import RunContext


class CodingAgentOptions(StandingContextOptions):
    """What every coding agent declares: the tool description its callers see, its standing-context files and,
    optionally, a drop-in file that replaces the coding harness's built-in system prompt."""

    description: str
    system_prompt: str | None = None


class CodingResult(BaseModel):
    """One brief's result. `usage` counts as OpenAI reports it; telemetry splits it into exclusive buckets."""

    completed: bool
    final_response: str
    usage: TokenUsage

    # docstr-coverage:excused `TODO(AE-392): document as_tool_output.`
    def as_tool_output(self) -> str:
        status = "completed" if self.completed else "did not complete"
        return f"[coding agent {status}]\n{self.final_response}"


@dataclass
class _NativeExecution:
    """Track the mailbox and cumulative snapshots shared by one execution's event readers."""

    mailbox: DelegateMailbox | None
    reported: TokenUsage
    latest: TokenUsage


class CodingAgentAdapter(Component):
    """Adapt a native provider to the registered brief, mailbox and usage contract."""

    Options = CodingAgentOptions

    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(  # noqa: DOC101, DOC103  # TODO(AE-392)
        self,
        name: str,
        options: CodingAgentOptions,
        *,
        developer_instructions: str | Callable[[], str] = "",
        research_context: Callable[[], str] = lambda: "",
        system_prompt: str = "",
    ) -> None:
        super().__init__(name, options)
        self._developer_instructions = developer_instructions
        self._research_context = research_context
        self.system_prompt = system_prompt
        # The latest brief's progress: when it last showed activity and the cumulative usage it last reported.
        self.last_activity: datetime | None = None
        self._execution: ContextVar[_NativeExecution] = ContextVar("native_execution")

    @property
    def _progress(self) -> _NativeExecution:
        """Resolve usage and mailbox state for this execution context.

        :returns: The active brief or an empty checkpoint for standalone extension calls.
        """
        progress = self._execution.get(None)
        if progress is None:
            progress = _NativeExecution(None, TokenUsage(), TokenUsage())
            self._execution.set(progress)
        return progress

    @property
    def mailbox(self) -> DelegateMailbox | None:
        """Resolve the current invocation's mailbox.

        :returns: The assigned mailbox for interactive work.
        """
        return self._progress.mailbox

    @property
    def usage_so_far(self) -> TokenUsage:
        """Expose the legacy partial-usage checkpoint to registered extensions.

        :returns: Most recent cumulative usage for the current brief.
        """
        return self._progress.latest

    @usage_so_far.setter
    def usage_so_far(self, total: TokenUsage) -> None:
        """Retain a legacy extension's partial result for final reconciliation.

        :param total: Cumulative token usage for this execution.
        """
        self._progress.latest = total

    @property
    # docstr-coverage:excused `TODO(AE-392): document developer_instructions.`
    def developer_instructions(self) -> str:
        source = self._developer_instructions
        return source() if callable(source) else source

    @property
    # docstr-coverage:excused `TODO(AE-392): document description.`
    def description(self) -> str:
        return self.options.description  # type: ignore[attr-defined]  # TODO(AE-394)

    async def run(self, brief: str, ctx: RunContext, *, mailbox: DelegateMailbox | None = None) -> CodingResult:
        """Execute a brief and reconcile its final or interrupted usage.

        :param brief: Admitted task or continuation.
        :param ctx: Workspace, telemetry and ledger for this run.
        :param mailbox: The assignment's mailbox for interactive execution.
        :returns: Completion status and native response.
        """
        blocks = [
            f"<{tag}>\n{text}\n</{tag}>"
            for tag, text in (
                ("research_context", self._research_context()),
                ("resource_status", await ctx.budget_status()),
            )
            if text
        ]
        if blocks:
            brief = "\n\n".join([*blocks, f"# Current task\n\n{brief}"])
        request = {"instructions": self.developer_instructions, "messages": [{"role": "user", "content": brief}]}
        previous = TokenUsage.model_validate(mailbox.store.get(mailbox.task_id).usage) if mailbox else TokenUsage()
        execution = _NativeExecution(mailbox, previous, previous.model_copy())
        token = self._execution.set(execution)
        self.last_activity, result = ctx.now(), None
        try:
            with ctx.telemetry.generation(self.name, ctx.model, request) as outcome:
                outcome.usage = TokenUsage()
                try:
                    result = await self.execute(brief, ctx)
                    outcome.output = result.final_response
                finally:
                    self.report_usage(result.usage if result else execution.latest, ctx)
        finally:
            self._execution.reset(token)
        return result

    def report_usage(self, total: TokenUsage, ctx: RunContext, *, request: Any = None) -> None:  # noqa: DOC101, DOC103  # TODO(AE-392)
        """Export and book the new part of a brief's cumulative usage as soon as a model call finishes.

        Repeated or stale snapshots add nothing. Counts are inclusive, as in TokenUsage; telemetry splits the
        increment into exclusive buckets. Request counts track accepted usage increments, not whole briefs.
        """
        execution = self._progress
        delta = TokenUsage(
            requests=1,
            **{
                key: count - getattr(execution.reported, key)
                for key, count in total.model_dump(exclude={"requests"}).items()
            },
        )
        if any(count < 0 for count in delta.model_dump().values()) or not delta.total_tokens:
            return
        execution.reported = total.model_copy(update={"requests": execution.reported.requests + 1})
        execution.latest = execution.reported.model_copy()
        if self.mailbox:
            self.mailbox.store.save_native_usage(self.mailbox.task_id, execution.latest.model_dump())
        ctx.usage.add(
            self.name,
            delta.input_tokens,
            delta.output_tokens,
            cached_input_tokens=delta.cached_input_tokens,
            cache_write_input_tokens=delta.cache_write_input_tokens,
            reasoning_output_tokens=delta.reasoning_output_tokens,
        )
        with ctx.telemetry.generation(f"{self.name}:usage", ctx.model, request) as outcome:
            outcome.usage = delta
            outcome.output = {"cumulative_usage": execution.latest.model_dump()}

    @abstractmethod
    async def execute(self, brief: str, ctx: RunContext) -> CodingResult:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """Run one delegated brief to completion in the workspace."""
