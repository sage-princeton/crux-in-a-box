"""Keep execution, timing and visible status together for a background coding assignment."""

import asyncio
from dataclasses import dataclass
from datetime import datetime

from crux_scaffold.coding_agent_adapter import CodingAgentAdapter, CodingResult


@dataclass
class CodingTask:
    """A worker's latest brief, retained until its result or cancellation is reported."""

    agent: CodingAgentAdapter
    execution: asyncio.Task[CodingResult]
    started: datetime
    cancelled: datetime | None = None

    def cancel(self, now: datetime) -> None:
        """Interrupt unfinished work once and retain its stop time for collection.

        :param now: Current run clock.
        """
        if not self.execution.done() and self.cancelled is None:
            self.cancelled = now
            self.execution.cancel()

    def running(self, now: datetime) -> str:
        """Describe elapsed execution time and last activity.

        :param now: Current run clock.
        :returns: Running status for this assignment.
        """
        last = max(self.started, self.agent.last_activity or self.started)
        return (
            f"running since {_stamp(self.started)} ({(now - self.started).total_seconds():.0f}s; "
            f"last activity {(now - last).total_seconds():.0f}s ago)"
        )

    def status(self, now: datetime) -> str:
        """Describe this uncollected assignment to the orchestrator.

        :param now: Current run clock.
        :returns: Short progress or cancellation status.
        """
        name = self.agent.name
        if self.cancelled:
            return f"`{name}` cancelled at {_stamp(self.cancelled)} (started {_stamp(self.started)}), not yet reported"
        if self.execution.done():
            return f"`{name}` finished, result not collected"
        return f"`{name}` {self.running(now)}"

    def result(self) -> str:
        """Report the completed worker's output, failure, or cancellation.

        :returns: Tool-visible terminal result.
        """
        if self.cancelled:
            return (
                f"[coding agent cancelled] {self.agent.name}: the scaffold cancelled the brief started {_stamp(self.started)} "
                f"at {_stamp(self.cancelled)} and stopped the worker. Partial changes from it may be in the workspace."
            )
        try:
            return self.execution.result().as_tool_output()
        except Exception as exc:  # noqa: BLE001 - Worker failures return to the caller.
            return f"error: Coding agent '{self.agent.name}' failed: {exc}"


def _stamp(moment: datetime) -> str:
    """Format a timestamp for a coding status message.

    :param moment: Timestamp to render.
    :returns: Timestamp with second precision.
    """
    return moment.isoformat(timespec="seconds")
