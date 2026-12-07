"""Prepare model input from one SDK conversation and its current run state."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from agents import FunctionTool, RunContextWrapper
from agents.models.interface import ModelProvider
from agents.run_config import CallModelData, ModelInputData

from crux_scaffold.context_strategies import ContextStrategy, is_standing_context, since_restart
from crux_scaffold.conversation_inbox import ConversationInbox
from crux_scaffold.delegate_mailboxes import DelegateMailbox
from crux_scaffold.openai_agents_sdk.conversation_history import ConversationHistory
from crux_scaffold.steering import is_envelope
from crux_scaffold.workspace import RunContext


@dataclass(frozen=True)
class AgentContext:
    """Select history and render fresh model input for one conversation."""

    name: str
    mailbox: DelegateMailbox | None
    inbox: ConversationInbox | None
    session_id: str | None
    history: ConversationHistory | None
    strategy: ContextStrategy
    run_context: RunContext
    read_research: Callable[[str], str]
    model_provider: ModelProvider
    cache_input: Callable[[ModelInputData], ModelInputData]
    restart_tools: set[str]
    pinned: list[dict]

    async def admit_mail(self) -> list[str]:
        """Admit pending mail and pin delegate messages through SDK tool continuations.

        :returns: Fresh PI envelopes to append to the model request.
        """
        if self.inbox is None or self.history is None:
            return []
        envelopes = await self.history.admit_mail(self.inbox)
        if self.inbox.recipient == "pi":
            return envelopes
        self.pinned.extend({"role": "user", "content": text} for text in envelopes)
        return []

    async def prepare(self, data: CallModelData[Any], annotations: list[str]) -> ModelInputData:
        """Prepare the request at the model-call boundary, including in-flight tool results.

        :param data: SDK input, instructions, active participant and run context.
        :param annotations: Fresh delivery and transport notices for this call.
        :returns: The selected and rendered request, ready for inference.
        """
        history = [item for item in data.model_data.input if not is_standing_context(item)]
        prompt_item = history[-1] if history and history[-1].get("role") == "user" else None
        if prompt_item is not None and is_envelope(prompt_item):
            prompt_item = None
        if self.pinned and self.history:
            stored = [item for item in await self.history.items() if not is_standing_context(item)]
            for index, item in enumerate(stored):
                if item in self.pinned and item not in history:
                    history.insert(index, item)
        if self.restart_tools:
            history = since_restart(history, self.restart_tools)
        ctx = self.run_context
        research = self.read_research(data.agent.name)
        status = await ctx.budget_status()
        request_context = {
            "instructions": data.model_data.instructions,
            "research": research,
            "resources": status,
            "tools": [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.params_json_schema,
                    "strict": tool.strict_json_schema,
                }
                for tool in await data.agent.get_all_tools(RunContextWrapper(data.context))
                if isinstance(tool, FunctionTool)
            ],
        }

        prepare_request = partial(
            self._prepare_request,
            request_context=request_context,
            prompt_item=prompt_item,  # type: ignore[arg-type]  # TODO(AE-394)
            annotations=annotations,
            pinned_steering=self.pinned,
        )
        items = list(
            await self.strategy.select_for_call(
                list(history),
                ctx=ctx,
                session_id=self.session_id,
                request_context=request_context,
                agent=data.agent,
                model_provider=self.model_provider,
                prepare_input=self.cache_input,
                research_context=lambda: self.read_research(data.agent.name),
                prepare_request=prepare_request,
            )
        )
        positions = {id(item): index for index, item in enumerate(history)}
        retained = [positions.get(id(item)) for item in items]
        self.run_context.telemetry.record(
            "context:select",
            "span",
            {
                "agent": data.agent.name,
                "strategy": self.strategy.type_name,
                "max_items": getattr(self.strategy.options, "max_items", None),
                "items_before": len(history),
            },
            {
                "items_selected": len(items),
                "items_dropped": len(history) - len(set(retained) - {None}),
                "retained_positions": retained,
            },
        )
        return prepare_request(items)

    def _prepare_request(
        self,
        selected: list[Any],
        *,
        request_context: dict[str, Any],
        prompt_item: dict | None,
        annotations: list[str],
        pinned_steering: list[dict],
    ) -> ModelInputData:
        """Render the same request for token checks and ordinary inference.

        :param selected: History selected by the context strategy.
        :param request_context: Fixed instructions and the latest research and resource context.
        :param prompt_item: Current user task to move to the trailing message.
        :param annotations: Steering transport notices for this call.
        :param pinned_steering: Delivered messages to replay until Runner reloads the session.
        :returns: Cache-formatted history followed by the current context and task.
        """
        items = list(selected)
        if prompt_item is not None:
            for index in range(len(items) - 1, -1, -1):
                if items[index] == prompt_item:
                    items.pop(index)
                    break
        items.extend(item for item in pinned_steering if item not in items)
        tail = [
            f"<research_context>\n{request_context['research']}\n</research_context>",
            *annotations,
            f"<resource_status>\n{request_context['resources']}\n</resource_status>",
        ]
        if prompt_item is not None:
            tail.append(f"# Current task\n\n{prompt_item['content']}")
        result = self.cache_input(ModelInputData(input=items, instructions=request_context["instructions"]))
        result.input.append({"role": "user", "content": "\n\n".join(tail)})
        return result
