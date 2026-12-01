"""Agent runtimes: the agent SDK that runs the declared agents (OpenAI Agents SDK today, Claude Agent SDK later).
A runtime wires the scaffold's SDK-neutral components (tools, coding agents, context strategy) into its SDK."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, Self

from crux_scaffold.components import Component, Options, Registry
from crux_scaffold.openai_agents_sdk.assembly import Assembly
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter
from crux_scaffold.openai_agents_sdk.turn_outcome import TurnOutcome
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.workspace import ReviewWorkspace

if TYPE_CHECKING:
    from crux_scaffold.telemetry import Telemetry


class AgentRuntime(Component):
    """The agent SDK that runs the declared agents. It builds one SDK agent per `[agents.<name>]` from the
    `Assembly` and runs the orchestrator's turns. See docs/extending.md for the contract."""

    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, name: str, options, *, assembly: Assembly) -> None:  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC107  # TODO(AE-392, AE-393)
        super().__init__(name, options)
        self.assembly = assembly
        self._delegation = DelegationLimiter(assembly.drop_in.config.delegation.max_concurrent)

    @abstractmethod
    async def __aenter__(self) -> Self:  # noqa: DOC201  # TODO(AE-392)
        """Start MCP servers and open the orchestrator's session."""

    @abstractmethod
    # docstr-coverage:excused `TODO(AE-392): document __aexit__.`
    async def __aexit__(self, *exc_info: object) -> None: ...

    @abstractmethod
    async def run(self, prompt: str, *, workflow: str) -> TurnOutcome:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """Send one prompt to the orchestrator, continuing its session. `workflow` names the turn in traces."""

    @abstractmethod
    async def judge(  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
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
        """Ask an isolated judge agent for a verdict. It has the named scaffold tools and no session, so it sees
        only the rubric, the evidence and what it checks itself. With review_workspace, bind every tool to that
        snapshot and omit workflow metadata from model inputs. With model, use that model through the run's
        provider instead of the run's model (a judge panel). Count every call as judge:<name>.
        Out of turns is a failing verdict, not an error."""

    @abstractmethod
    def describe(self) -> list[str]:  # noqa: DOC201  # TODO(AE-392)
        """One line per agent: its tools, delegates and MCP servers."""

    def coding_status(self) -> str:  # noqa: DOC201  # TODO(AE-392)
        """One line on background coding briefs that are running, finished but uncollected, or cancelled and not yet
        reported, for the orchestrator's research context; empty when there are none."""
        return ""

    @classmethod
    @abstractmethod
    async def probe(  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        cls, env: Mapping[str, str], prompt: str, telemetry: Telemetry, *, options: Options | None = None
    ) -> str:
        """One model call using optional validated runtime settings, without running the drop-in's loop."""


RUNTIMES: Registry[AgentRuntime] = Registry("agent runtime")
