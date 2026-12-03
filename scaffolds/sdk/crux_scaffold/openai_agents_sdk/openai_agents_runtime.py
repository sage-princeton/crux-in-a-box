"""
NB: this SDK works with any model that is "openai-compatible", e.g., it's not
specific to OpenAI models. This supports, for example, Google Vertex models
out of the box.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, Self

from agents import (
    Agent,
    RunConfig,
    Runner,
    set_tracing_disabled,
)
from agents.exceptions import MaxTurnsExceeded
from agents.run_config import CallModelData, ModelInputData
from openai import BadRequestError
from openinference.instrumentation import TraceConfig
from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.components import count_limit
from crux_scaffold.context_strategies import ContextStrategy
from crux_scaffold.conversation import Conversation
from crux_scaffold.errors import InvalidDropInError, ModelRequestError
from crux_scaffold.openai_agents_sdk.agent_context import AgentContext
from crux_scaffold.openai_agents_sdk.agent_inventory import AgentInventory
from crux_scaffold.openai_agents_sdk.coding_tasks import CodingTasks
from crux_scaffold.openai_agents_sdk.conversation_history import ConversationHistory
from crux_scaffold.openai_agents_sdk.custom_agent import active_context, sdk_workflow
from crux_scaffold.openai_agents_sdk.delegates import Delegates
from crux_scaffold.openai_agents_sdk.model_connection import ModelConnection
from crux_scaffold.openai_agents_sdk.model_provider import ModelProvider
from crux_scaffold.openai_agents_sdk.runtime_config import RuntimeConfig
from crux_scaffold.openai_agents_sdk.usage_hooks import UsageHooks
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.telemetry import Telemetry
from crux_scaffold.tools import validate_review_tools
from crux_scaffold.workspace import ReviewWorkspace

JUDGE = "judge"


class OpenAIAgentsRuntime:
    """Agents are SDK Agents; delegates are tools, so each delegated call starts from a fresh context holding only
    its brief. The orchestrator's conversation lives in the context strategy's session."""

    def __init__(
        self,
        inventory: AgentInventory,
        context_strategy: ContextStrategy,
        coding_tasks: CodingTasks,
        delegates: Delegates | None,
        config: RuntimeConfig,
        research_context: Callable[[str], str],
    ) -> None:
        """Bind the collaborators assembled for this run.

        :param inventory: Run-owned SDK agents and their tool and connection bindings.
        :param context_strategy: Persistent session and input selection strategy.
        :param coding_tasks: Background coding task state.
        :param delegates: Interactive delegation for this run.
        :param config: Validated runtime settings.
        :param research_context: Callback for refreshed per-agent instructions.
        """
        self.inventory = inventory
        self.context = inventory.connections.context
        self.drop_in = inventory.connections.drop_in
        self.context_strategy = context_strategy
        self._coding_tasks = coding_tasks
        self.delegates = delegates
        self.config = config
        self.research_context = research_context
        self.run_config = RunConfig(call_model_input_filter=self._select_input)
        self._steering_items: list[dict] = []
        self._restart_tools: set[str] = set()

    # docstr-coverage:excused `TODO(AE-392): document build.`
    def build(self) -> None:
        if self.inventory.agents:
            return
        config = self.drop_in.config
        if self.delegates and any(
            spec.delegates for name, spec in config.agents.items() if name != config.orchestrator
        ):
            raise InvalidDropInError("interactive_delegates supports direct PI delegates only")
        self._restart_tools = {
            name
            for name in config.agents[config.orchestrator].tools
            if self.inventory.tools[name].type_name == "restart_context"
        }
        self.inventory.build(
            self.run_config,
            self.context_for,
            count_limit(self.config.max_turns),
            communication_tools=self.delegates.tools_for if self.delegates else None,
        )

    # docstr-coverage:excused `TODO(AE-392): document __aenter__.`
    async def __aenter__(self) -> Self:
        trace_agents_sdk(self.context.telemetry)
        self.build()
        if self.delegates:
            self.delegates.recover()
        try:
            check_names = self.inventory.check_result_names if self.config.background_coding or self.delegates else None
            await self.inventory.connections.open(
                check_names, escalate=any(tool.type_name == "escalate" for tool in self.inventory.tools.values())
            )
            self.session = self.context_strategy.session(self.drop_in.config.orchestrator, self.context)
        except BaseException as exc:
            await self.inventory.connections.close()
            self.inventory.connections.startup_failed(exc)
            raise
        return self

    # docstr-coverage:excused `TODO(AE-392): document __aexit__.`
    async def __aexit__(self, *exc_info: object) -> None:
        try:
            if self.delegates:
                await self.delegates.close()
            await self._coding_tasks.cancel()
        finally:
            await self.inventory.connections.close()

    # docstr-coverage:excused `TODO(AE-392): document run.`
    async def run(self, prompt: str, *, workflow: str) -> AgentOutcome:
        self._steering_items = []
        name = self.drop_in.config.orchestrator
        try:
            prompt_input = await self._turn_input(prompt, workflow)
            with sdk_workflow(workflow):
                outcome = await self.inventory[name].run(Conversation(name, prompt_input))
            remaining = await self._coding_tasks.drain()
            if remaining:
                report = "Scaffold coding completion report (uncollected delegate outputs):\n\n" + "\n\n".join(
                    remaining
                )
                await self.session.add_items([{"role": "user", "content": report}])
            outcome.final_output = "\n\n".join(part for part in [outcome.final_output, *remaining] if part)
            if self.delegates:
                outstanding = [task for task in self.delegates.status() if not task["collected"]]
                if outstanding:
                    outcome = AgentOutcome(
                        completed=False,
                        final_output=(
                            "Delegate work is outstanding. Read delegate_inbox, answer questions, and collect results "
                            "before finishing. Interrupt work explicitly if it should stop.\n" + json.dumps(outstanding)
                        ),
                    )
            self._pending_turn_path().unlink(missing_ok=True)
            return outcome
        except BaseException as exc:
            if self.delegates:
                await self.delegates.close()
            await self._coding_tasks.cancel()
            # Compaction has already had its chance to shrink an oversized request.
            if isinstance(exc, BadRequestError):
                raise ModelRequestError from None
            raise

    def _pending_turn_path(self) -> Path:  # noqa: DOC201  # TODO(AE-392)
        """Locate the orchestrator's durable input-admission marker outside its workspace."""
        name = self.drop_in.config.orchestrator
        return self.context.state_dir / f"pending-turn-{hashlib.sha256(name.encode()).hexdigest()}.json"

    async def _turn_input(self, prompt: str, workflow: str) -> str | None:
        """Resume an interrupted turn without saving its task twice.

        :param prompt: Loop-supplied task, retained unchanged in the SDK session.
        :param workflow: Phase identity distinguishing pending tasks with identical text.
        :returns: The new task, or no additional input when that pending task is already durable.
        """
        path = self._pending_turn_path()
        identity = {"workflow": workflow, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
        history = await self.session.get_items()
        if path.exists():
            pending = json.loads(path.read_text())
            index = pending["history_items"]
            if all(pending.get(key) == value for key, value in identity.items()) and 0 <= index < len(history):
                item = history[index]
                if item.get("role") == "user" and item.get("content") == prompt:
                    return None
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({**identity, "history_items": len(history)}))
        temporary.replace(path)
        return prompt

    def coding_status(self) -> str:
        """Report coding briefs that are still visible to the orchestrator.

        :returns: Current coding status for the research context.
        """
        return self._coding_tasks.status()

    # docstr-coverage:excused `TODO(AE-392): document judge.`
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
        ctx = self.context
        if review_workspace is not None:
            validate_review_tools([self.inventory.tools[tool] for tool in tools])
            ctx = replace(ctx, workspace=review_workspace)
        agent = Agent(
            name=JUDGE if review_workspace is not None else f"{JUDGE}:{name}",
            instructions=rubric,
            output_type=Verdict,
            model=self.inventory.connections.connection.model(JUDGE, model),
            model_settings=self.inventory.connections.connection.settings(),
            tools=[self.inventory.function_tool(tool, ctx) for tool in tools],
        )
        try:
            result = await Runner.run(
                agent,
                evidence,
                context=ctx,
                max_turns=max_turns,
                hooks=UsageHooks(ctx.usage, f"{JUDGE}:{name}"),
                run_config=RunConfig(
                    workflow_name=f"{JUDGE}:{name}",
                    call_model_input_filter=partial(self._select_cache_input, model=model or ctx.model),
                ),
            )
        except BadRequestError:
            raise ModelRequestError from None
        except MaxTurnsExceeded:
            return Verdict(
                passed=False,
                next_prompt=None,
                feedback=f"The judge ran out of turns ({max_turns}) before reaching a verdict.",
            )
        return result.final_output

    def describe(self) -> list[str]:
        """Describe the effective SDK configuration.

        :returns: The provider and each agent’s tool and server bindings.
        """
        self.build()
        return self.inventory.describe()

    def context_for(self, name: str, conversation: Conversation) -> AgentContext:
        """Bind a participant to the correct session and input grants.

        :param name: Configured participant.
        :param conversation: Durable identity or an isolated invocation.
        :returns: Per-execution SDK context.
        """
        is_orchestrator = name == self.drop_in.config.orchestrator
        session = getattr(self, "session", None) if is_orchestrator and conversation.id == name else None
        if session is None and conversation.id is not None:
            session = self.context_strategy.session(conversation.id, self.context)
        inbox = self.delegates.pi_inbox if self.delegates and is_orchestrator else None
        if conversation.mailbox is not None:
            inbox = conversation.mailbox.inbox
        return AgentContext(
            inbox=inbox,
            name=name,
            mailbox=conversation.mailbox,
            session_id=conversation.id,
            history=ConversationHistory(session) if session is not None else None,
            strategy=self.context_strategy,
            run_context=self.context,
            read_research=self.research_context,
            model_provider=self.run_config.model_provider,
            cache_input=self._cache_input,
            restart_tools=self._restart_tools if is_orchestrator else set(),
            pinned=self._steering_items if is_orchestrator else [],
        )

    async def _select_input(self, data: CallModelData[Any]) -> ModelInputData:
        """Hand off pending messages and prepare input for this SDK call.

        :param data: Active SDK model request.
        :returns: Prepared model input.
        :raises InvalidDropInError: When steering delivery cannot be made durable.
        """
        name = data.agent.name
        is_orchestrator = name == self.drop_in.config.orchestrator
        steering = self.context.steering
        annotations = []
        agent_context = active_context()
        if agent_context is None or agent_context.name != name:
            agent_context = self.context_for(name, Conversation(name if is_orchestrator else None, None))
        if self.delegates:
            if is_orchestrator:
                annotations.append("<delegate_status>\n" + json.dumps(self.delegates.status()) + "\n</delegate_status>")
            annotations.extend(await agent_context.admit_mail())
            self.delegates.flush_events()
        if steering and is_orchestrator:
            await steering.poll()
            pending = steering.pending()
            if pending:
                for message in pending:
                    envelope = steering.envelope(message)
                    try:
                        assert agent_context.history is not None
                        history = await agent_context.history.items()
                        if envelope not in history:
                            await agent_context.history.session.add_items([envelope])  # type: ignore[list-item]  # TODO(AE-394)
                            history.append(envelope)  # type: ignore[arg-type]  # TODO(AE-394)
                        if envelope not in data.model_data.input:
                            agent_context.pinned.append(envelope)
                        steering.delivered(message["ts"])
                    except Exception:  # noqa: BLE001 - Session backends must fail closed without exposing raw errors.
                        status = (
                            "delivery_failed: check conversation/state storage; restart with the same state directory"
                        )
                        steering.state["status"] = status
                        steering.save()
                        steering.event("delivery_failed", message_id=message["ts"], status=status)
                        raise InvalidDropInError(status) from None
            if steering.state["status"] != "ok":
                annotations.append(f"Steering transport status: {steering.state['status']}")
        return await agent_context.prepare(data, annotations)

    # docstr-coverage:excused `TODO(AE-392): document _select_cache_input.`
    async def _select_cache_input(self, data: CallModelData[Any], *, model: str) -> ModelInputData:
        return self._cache_input(data.model_data, model=model)

    def _cache_input(self, data: ModelInputData, *, model: str | None = None) -> ModelInputData:  # noqa: DOC101, DOC103, DOC201  # TODO(AE-392)
        """OpenRouter translates these text boundaries to Claude's cache_control blocks.

        Mark stable instructions and retained conversation, never the replaced status tail.
        Normalize text consistently on every request and copy it so markers cannot enter sessions.
        """
        provider = self.config.model_provider
        if (
            provider.type != "openai-compatible"
            or provider.base_url is None
            or provider.base_url.host != "openrouter.ai"
            or not (model or self.context.model).removeprefix("~").startswith("anthropic/")
        ):
            return data
        selected = list(data.input)
        if data.instructions:
            selected.insert(0, {"role": "developer", "content": data.instructions})
        candidates = []
        explicit = False
        for index, item in enumerate(selected):
            if not isinstance(item, dict):
                continue
            field = "output" if item.get("type") == "function_call_output" else "content"
            if field == "content" and item.get("role") not in {"user", "developer", "system"}:
                continue
            content = item.get(field)
            if isinstance(content, str):
                content = [{"type": "input_text", "text": content}]
            elif isinstance(content, list):
                content = [dict(part) if isinstance(part, dict) else part for part in content]
            else:
                continue
            explicit |= any(isinstance(part, dict) and "prompt_cache_breakpoint" in part for part in content)
            texts = [
                position
                for position, part in enumerate(content)
                if isinstance(part, dict) and part.get("type") == "input_text" and part.get("text")
            ]
            if not texts:
                continue
            selected[index] = {**item, field: content}  # type: ignore[call-overload]  # TODO(AE-394)
            candidate = (index, field, texts[-1])
            candidates.append(candidate)
        if candidates and not explicit:
            for index, field, position in {candidates[0], candidates[-1]}:
                selected[index][field][position]["prompt_cache_breakpoint"] = {"mode": "explicit"}  # type: ignore[literal-required]  # TODO(AE-394)
        return ModelInputData(input=selected, instructions=None)


# docstr-coverage:excused `TODO(AE-392): document trace_agents_sdk.`
def trace_agents_sdk(telemetry: Telemetry) -> None:
    set_tracing_disabled(not telemetry.sdk_tracing)
    if telemetry.sdk_tracing:
        instrument_agents_sdk()


def instrument_agents_sdk() -> None:
    """Export Agents SDK spans through OpenTelemetry (and so into Langfuse) instead of to the OpenAI platform.

    Langfuse reads a generation's input and output from `input.value` and `output.value`. The per-message copies
    (`llm.input_messages.*`) grow with the conversation, and past OpenTelemetry's 128-attribute limit they evict a
    span's oldest attributes: Langfuse's session, tags, model and usage."""
    instrumentor = OpenAIAgentsInstrumentor()
    if not instrumentor.is_instrumented_by_opentelemetry:
        instrumentor.instrument(config=TraceConfig(hide_input_messages=True, hide_output_messages=True))


async def probe_model(
    env: Mapping[str, str], prompt: str, telemetry: Telemetry, *, model_provider: ModelProvider
) -> str:
    """Run a single traced model call through the configured provider.

    :param env: Run environment containing model and credentials.
    :param prompt: Probe request.
    :param telemetry: Tracing backend for the probe.
    :param model_provider: Validated endpoint settings.
    :returns: Text produced by the model.
    :raises InvalidDropInError: If the run does not declare a model.
    """
    trace_agents_sdk(telemetry)
    model = env.get("CRUX_MODEL")
    if not model:
        raise InvalidDropInError("CRUX_MODEL is not set")
    async with AsyncExitStack() as stack:
        connection = ModelConnection(model_provider, env)
        connection.prepare()
        if connection.client:
            await stack.enter_async_context(connection.client)
        agent = Agent(
            name="probe",
            instructions="Reply with exactly the text you are asked for.",
            model=connection.model("probe"),
            model_settings=connection.settings(),
        )
        return str((await Runner.run(agent, prompt, max_turns=1)).final_output)
