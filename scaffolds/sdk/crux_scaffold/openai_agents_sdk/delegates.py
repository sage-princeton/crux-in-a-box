"""Own interactive delegate execution, task recovery and participant mail for one run."""

from contextvars import ContextVar
from dataclasses import replace

from agents import FunctionTool, Runner

from crux_scaffold.components import count_limit
from crux_scaffold.context_strategies import ContextStrategy
from crux_scaffold.delegate_mailboxes import DelegateMailbox, DelegateMailboxes
from crux_scaffold.delegate_task_record import DelegateTaskRecord
from crux_scaffold.delegate_tasks import DelegateTasks
from crux_scaffold.openai_agents_sdk.agent_inventory import AgentInventory
from crux_scaffold.openai_agents_sdk.communication_tools import CommunicationTools
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter


class Delegates:
    """Bind the run's configured participants to durable interactive assignments."""

    def __init__(
        self, inventory: AgentInventory, limiter: DelegationLimiter, strategy: ContextStrategy, wait_limit: float | None
    ) -> None:
        """Assemble the task coordinator and its durable mailboxes.

        :param inventory: Participants resolved by name when work starts.
        :param limiter: Shared capacity for active delegates.
        :param strategy: Session and context policy for custom agents.
        :param wait_limit: Maximum duration of a PI inbox wait.
        """
        self._inventory = inventory
        self._limiter = limiter
        context = inventory.connections.context
        self._mailboxes = DelegateMailboxes(context.state_dir / "delegates.sqlite")
        self._tasks = DelegateTasks(self._mailboxes, self._execute, context.telemetry)
        self._strategy = strategy
        self._active: ContextVar[tuple[str, DelegateMailbox, list[dict]] | None] = ContextVar(
            "delegate_assignment", default=None
        )
        self._tools = CommunicationTools(
            self._tasks, inventory.connections.drop_in.config.orchestrator, wait_limit, self._mailbox_for
        )

    def recover(self) -> None:
        """Mark work from a previous process as interrupted, retaining its identity."""
        self._mailboxes.recover()

    def status(self) -> list[dict]:
        """Read the latest status of each configured delegate.

        :returns: Public task summaries for the PI.
        """
        return self._tasks.status()

    async def close(self) -> None:
        """Stop active work and flush lifecycle events before transports close."""
        await self._tasks.close()

    def flush_events(self) -> None:
        """Export persisted delegate events to the run trace."""
        self._tasks.flush_events()

    def assignment(self, caller: str) -> tuple[DelegateMailbox, list[dict]] | None:
        """Resolve the SDK assignment scoped to the calling participant.

        :param caller: Configured participant requesting its own inbox.
        :returns: The active mailbox and pinned envelopes for that participant.
        """
        active = self._active.get()
        return (active[1], active[2]) if active and active[0] == caller else None

    @property
    def mailboxes(self) -> DelegateMailboxes:
        """Access the mail store for SDK session handoff.

        :returns: Run-scoped delivery store.
        """
        return self._mailboxes

    def _mailbox_for(self, caller: str) -> DelegateMailbox | None:
        """Resolve the reporting participant's task at invocation time.

        :param caller: Name bound to the SDK tool.
        :returns: Its own active mailbox, when assigned.
        """
        active = self.assignment(caller)
        return active[0] if active else None

    def tools_for(self, caller: str) -> list[FunctionTool]:
        """Bind dispatch grants and communication controls for one configured caller.

        :param caller: Custom agent receiving these tools.
        :returns: Permitted dispatch and communication tools in declaration order.
        """
        configurations = self._inventory.configurations
        orchestrator = self._inventory.connections.drop_in.config.orchestrator
        if caller != orchestrator and caller not in configurations[orchestrator].delegates:
            return []
        grants = configurations[caller].delegates
        dispatch = [self._tools.dispatch(name, configurations[name].description) for name in grants]
        return dispatch + self._tools.for_caller(caller)

    async def _execute(self, task: DelegateTaskRecord, prompt: str) -> str:
        """Run the assigned participant to completion.

        :param task: Durable assignment.
        :param prompt: Input for this execution.
        :returns: Delegate output for collection.
        :raises RuntimeError: When the coding worker fails to complete.
        """
        ctx = self._inventory.connections.context
        name = task.name
        mailbox = self._mailboxes.delegate(task.id)
        if name in self._inventory.coding_agents:
            if prompt != task.brief and not self._mailboxes.get(task.id).conversation_id:
                prompt = task.brief + "\n\n" + prompt
            async with self._limiter.slot(background=True):
                result = await self._inventory.coding_agents[name].run(prompt, ctx, mailbox=mailbox)
            if not result.completed:
                raise RuntimeError(result.as_tool_output())
            return result.as_tool_output()
        session = self._strategy.session(task.id, ctx)
        if prompt != task.brief and not await session.get_items():
            prompt = task.brief + "\n\n" + prompt
        # Persist the incoming turn before inference so injected mail retains its true chronological position.
        await session.add_items([{"role": "user", "content": prompt}])
        token = self._active.set((name, mailbox, []))
        try:
            async with self._limiter.slot(background=True):
                result = await Runner.run(  # type: ignore[assignment]  # TODO(AE-394)
                    self._inventory.agents[name],
                    [],
                    context=ctx,
                    session=session,
                    hooks=self._inventory.hooks,
                    max_turns=count_limit(self._inventory.connections.drop_in.config.agents[name].max_turns),
                    run_config=replace(self._inventory.run_config, workflow_name=f"delegate:{name}:{task.id}"),
                )
                return str(result.final_output)  # type: ignore[attr-defined]  # TODO(AE-394)
        finally:
            self._active.reset(token)
