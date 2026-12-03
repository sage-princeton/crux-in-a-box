"""Own interactive delegate execution, task recovery and participant mail for one run."""

from agents import FunctionTool

from crux_scaffold.conversation import Conversation
from crux_scaffold.conversation_inbox import ConversationInbox
from crux_scaffold.delegate_mailboxes import DelegateMailbox, DelegateMailboxes
from crux_scaffold.delegate_task_record import DelegateTaskRecord
from crux_scaffold.delegate_tasks import DelegateTasks
from crux_scaffold.openai_agents_sdk.agent_inventory import AgentInventory
from crux_scaffold.openai_agents_sdk.communication_tools import CommunicationTools
from crux_scaffold.openai_agents_sdk.custom_agent import active_context
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter


class Delegates:
    """Bind the run's configured participants to durable interactive assignments."""

    def __init__(self, inventory: AgentInventory, limiter: DelegationLimiter, wait_limit: float | None) -> None:
        """Assemble the task coordinator and its durable mailboxes.

        :param inventory: Participants resolved by name when work starts.
        :param limiter: Shared capacity for active delegates.
        :param wait_limit: Maximum duration of a PI inbox wait.
        """
        self._inventory = inventory
        self._limiter = limiter
        context = inventory.connections.context
        self._mailboxes = DelegateMailboxes(context.state_dir / "delegates.sqlite")
        self.pi_inbox = ConversationInbox(self._mailboxes, "pi")
        self._tasks = DelegateTasks(self._mailboxes, self._execute, context.telemetry)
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

    def _mailbox_for(self, caller: str) -> DelegateMailbox | None:
        """Resolve the reporting participant's task at invocation time.

        :param caller: Name bound to the SDK tool.
        :returns: Its own active mailbox, when assigned.
        """
        active = active_context()
        return active.mailbox if active and active.name == caller else None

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

    async def _execute(self, task: DelegateTaskRecord, conversation: Conversation) -> str:
        """Execute the task under its run-wide capacity limit.

        :param task: Durable assignment.
        :param conversation: Admitted input and mailbox.
        :returns: Output for the task coordinator to collect.
        :raises RuntimeError: When the participant exhausts its execution limit.
        """
        async with self._limiter.slot(background=True):
            if task.name in self._inventory.coding_agents:
                assert conversation.mailbox is not None
                stored = conversation.mailbox.store.get(task.id)
                prompt = conversation.input_for(has_history=bool(stored.conversation_id))
                assert prompt is not None
                result = await self._inventory.coding_agents[task.name].run(
                    prompt, self._inventory.connections.context, mailbox=conversation.mailbox
                )
                if not result.completed:
                    raise RuntimeError(result.as_tool_output())
                return result.as_tool_output()
            outcome = await self._inventory[task.name].run(conversation)
            if not outcome.completed:
                raise RuntimeError("Delegate reached its maximum number of turns.")
            return outcome.final_output
