"""Manage coding briefs, their completion reports and cancellation."""

from __future__ import annotations

import asyncio

from crux_scaffold.coding_agent_adapter import CodingAgentAdapter, CodingResult
from crux_scaffold.openai_agents_sdk.coding_task import CodingTask
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter
from crux_scaffold.workspace import RunContext


class CodingTasks:
    """Run coding delegates and own their uncollected background tasks."""

    def __init__(
        self,
        context: RunContext,
        delegation: DelegationLimiter,
        *,
        starts_in_background: bool,
        wait_seconds: float | None,
    ) -> None:
        """Track running, completed and cancelled coding briefs for one run.

        :param context: Active invocation or workspace context.
        :param delegation: Shared run-wide delegation limiter.
        :param starts_in_background: Whether new coding briefs return immediately.
        :param wait_seconds: Time limit for a result wait, or unlimited.
        """
        self.start_in_background = starts_in_background
        self._context = context
        self._delegation = delegation
        self.wait_seconds = wait_seconds
        self._tasks: dict[str, CodingTask] = {}

    async def run(self, agent: CodingAgentAdapter, brief: str) -> str:
        """Start a coding brief or return its foreground result.

        :param agent: Agent or worker handling the request.
        :param brief: Task sent to the coding worker.
        :returns: Completion output or background start status.
        """
        ctx = self._context

        async def execute() -> CodingResult:
            """Run the coding worker under the shared delegation limit.

            :returns: Result reported by the worker.
            """
            async with self._delegation.slot(background=self.start_in_background):
                return await agent.run(brief, ctx)

        if self.start_in_background:
            previous = self._tasks.get(agent.name)
            if previous and previous.cancelled is None:
                if previous.execution.done():
                    return f"error: Collect {agent.name}_result before starting another brief for '{agent.name}'."
                return (
                    f"error: '{agent.name}' is still {previous.running(ctx.now())}. Check it with "
                    f"{agent.name}_result(wait=false) or collect it with {agent.name}_result(wait=true) "
                    "before starting another brief."
                )
            self._tasks[agent.name] = CodingTask(agent, asyncio.create_task(execute()), ctx.now())
            return (
                f"[coding agent started] {agent.name}. Choose rest durations while it works; "
                f"call {agent.name}_result(wait=false) to check or {agent.name}_result(wait=true) to await "
                "and collect the result."
                + (
                    f" Its previous brief was cancelled at {previous.cancelled.isoformat(timespec='seconds')}; partial changes from it may be "
                    "in the workspace."
                    if previous and previous.cancelled
                    else ""
                )
            )
        return (await execute()).as_tool_output()

    async def collect(self, name: str, *, wait: bool, timeout: float | None = None) -> str:
        """Inspect or collect a coding brief, optionally waiting for completion.

        :param name: Configured agent, worker or server name.
        :param wait: Whether to wait for a running brief.
        :param timeout: Maximum time to wait for the result.
        :returns: Result, cancellation report or running status.
        """
        task = self._tasks.get(name)
        if task is not None and wait and not task.execution.done():
            async with self._delegation.suspend_current():
                await asyncio.wait([task.execution], timeout=timeout)
        if task is None or self._tasks.get(name) is not task:
            return f"error: No uncollected coding task for '{name}'."
        if not task.execution.done():
            waited = f" Waited {timeout:g}s; the brief continues." if wait and timeout is not None else ""
            return (
                f"[coding agent running] {name}: {task.running(self._context.now())}.{waited} "
                f"Use rest before checking again, or call {name}_result(wait=true)."
            )
        del self._tasks[name]
        if task.execution.cancelled() and task.cancelled is None:
            return f"error: No uncollected coding task for '{name}'."
        return task.result()

    async def drain(self) -> list[str]:
        """Collect all outstanding briefs before completing the orchestrator turn.

        :returns: Completion reports in task order.
        """
        return [
            f"{name}: {await self.collect(name, wait=True)}"
            for name, task in list(self._tasks.items())
            if task.cancelled is None
        ]

    async def cancel(self) -> None:
        """Cancel unfinished briefs and retain their timestamps for later reporting."""
        tasks = list(self._tasks.values())
        now = self._context.now()
        for task in tasks:
            task.cancel(now)
        await asyncio.gather(*(task.execution for task in tasks), return_exceptions=True)

    def status(self) -> str:
        """Describe coding results and cancellations that the orchestrator has not collected.

        :returns: A summary for the orchestrator’s research context.
        """
        now = self._context.now()
        entries = [task.status(now) for task in self._tasks.values()]
        return f"Coding briefs: {'; '.join(entries)}." if entries else ""
