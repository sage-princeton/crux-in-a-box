"""Execute configured research participants through the OpenAI Agents SDK."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from agents import Agent as SdkAgent
from agents import FunctionTool, RunConfig, Runner
from agents.exceptions import MaxTurnsExceeded
from pydantic import BaseModel

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.conversation import Conversation
from crux_scaffold.openai_agents_sdk.agent_context import AgentContext
from crux_scaffold.openai_agents_sdk.usage_hooks import UsageHooks
from crux_scaffold.workspace import RunContext

_active_context: ContextVar[AgentContext | None] = ContextVar("active_agent_context", default=None)
_workflow: ContextVar[str | None] = ContextVar("agent_workflow", default=None)


@contextmanager
def sdk_workflow(name: str) -> Iterator[None]:
    """Scope SDK trace attribution to a workflow invocation.

    :param name: Workflow or delegate trace label.
    :yields: The execution scope, restored on exit.
    """
    token = _workflow.set(name)
    try:
        yield
    finally:
        _workflow.reset(token)


def active_context() -> AgentContext | None:
    """Look up the conversation currently executing on this task.

    :returns: SDK input context, or None outside a participant invocation.
    """
    return _active_context.get()


@dataclass(frozen=True)
class CustomAgent:
    """A configured SDK participant with per-conversation history and model input."""

    sdk_agent: SdkAgent
    delegates: tuple[str, ...]
    max_turns: int | None
    context_for: Callable[[str, Conversation], AgentContext | RunContext]
    hooks: UsageHooks
    run_config: RunConfig

    async def run(self, conversation: Conversation) -> AgentOutcome:
        """Execute or resume using the SDK-owned model and tool loop.

        :param conversation: Admitted SDK conversation.
        :returns: Output and completion status, including an exhausted turn limit.
        """
        conversation.assignment_for(self.sdk_agent.name)
        binding = self.context_for(self.sdk_agent.name, conversation)
        context = binding if isinstance(binding, AgentContext) else None
        run_context = binding.run_context if isinstance(binding, AgentContext) else binding
        history = context.history if context else None
        prompt = conversation.prompt
        if conversation.mailbox is not None and history is not None:
            existing = conversation.resuming and bool(await history.items())
            prompt = conversation.input_for(has_history=existing)
            if prompt is not None:
                await history.session.add_items([{"role": "user", "content": prompt}])
            prompt = None
        token = _active_context.set(context)
        try:
            result = await Runner.run(
                self.sdk_agent,
                prompt if prompt is not None else [],
                context=run_context,
                session=history.session if history is not None else None,
                hooks=self.hooks,
                max_turns=self.max_turns,
                run_config=replace(
                    self.run_config,
                    workflow_name=(
                        f"delegate:{self.sdk_agent.name}:{conversation.mailbox.task_id}"
                        if conversation.mailbox
                        else _workflow.get() or self.run_config.workflow_name
                    ),
                ),
            )
        except MaxTurnsExceeded:
            return AgentOutcome(final_output="", completed=False)
        finally:
            _active_context.reset(token)
        output = result.final_output
        return AgentOutcome(
            final_output=output.model_dump_json() if isinstance(output, BaseModel) else str(output), completed=True
        )

    def as_tool(self, description: str) -> FunctionTool:
        """Preserve SDK nested invocation semantics for a foreground delegate.

        :param description: Configured description for the calling model.
        :returns: SDK tool preserving its schema, nested context and error reporting.
        """
        return self.sdk_agent.as_tool(
            tool_name=self.sdk_agent.name,
            tool_description=description,
            max_turns=self.max_turns if self.max_turns is not None else sys.maxsize,
            hooks=self.hooks,
            run_config=self.run_config,
        )
