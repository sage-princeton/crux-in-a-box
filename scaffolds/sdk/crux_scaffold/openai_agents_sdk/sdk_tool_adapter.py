"""Adapt scaffold tools and coding delegates to SDK function tools."""

from __future__ import annotations

import base64
from collections.abc import Awaitable, Callable, Iterable, Mapping
from functools import partial
from typing import Any

from agents import FunctionTool
from agents.strict_schema import ensure_strict_json_schema
from agents.tool import ToolOutputImage, ToolOutputText
from agents.tool_context import ToolContext
from pydantic import BaseModel, ValidationError

from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.errors import ToolError
from crux_scaffold.openai_agents_sdk.brief_arguments import BriefArguments
from crux_scaffold.openai_agents_sdk.coding_result_arguments import CodingResultArguments
from crux_scaffold.openai_agents_sdk.coding_tasks import CodingTasks
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter
from crux_scaffold.tools import Tool, ToolImage, ToolOutput
from crux_scaffold.workspace import RunContext


class SdkToolAdapter:
    """Adapt scaffold tools and coding delegates to SDK definitions and invocation callbacks."""

    def __init__(
        self,
        tools: Mapping[str, Tool],
        coding_agents: Mapping[str, CodingAgentAdapter],
        coding_tasks: CodingTasks,
        delegation: DelegationLimiter,
    ) -> None:
        """Bind the declared tools and workers to their shared task and capacity state.

        :param tools: Declared tools available in the run.
        :param coding_agents: Declared coding workers by name.
        :param coding_tasks: Shared coding task state.
        :param delegation: Shared run-wide delegation limiter.
        """
        self.tools = tools
        self._coding_agents = coding_agents
        self._coding_tasks = coding_tasks
        self._delegation = delegation

    @property
    def coding_agents(self) -> Mapping[str, CodingAgentAdapter]:
        """Expose the configured coding workers for interactive delegation.

        :returns: Coding workers indexed by name.
        """
        return self._coding_agents

    @property
    def starts_in_background(self) -> bool:
        """Report whether coding delegates return before completion.

        :returns: Whether the task is started asynchronously.
        """
        return self._coding_tasks.start_in_background

    @staticmethod
    def function(tool: Tool, context: RunContext) -> FunctionTool:
        """Adapt a scaffold tool and its argument schema to the SDK.

        :param tool: Tool being adapted or invoked.
        :param context: Active invocation or workspace context.
        :returns: Configured SDK tool.
        """
        return FunctionTool(
            name=tool.name,
            description=tool.description,
            on_invoke_tool=partial(SdkToolAdapter._invoke_function, tool, context),
            params_json_schema=_schema(tool.Arguments),
        )

    def coding(self, name: str) -> FunctionTool:
        """Expose a named coding worker as an SDK tool.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        return self._coding_tool(self._coding_agents[name])

    def results(self, delegates: Iterable[str]) -> list[FunctionTool]:
        """Build result-collection tools for declared background workers.

        :param delegates: Delegates declared by the calling agent.
        :returns: Generated result tools in declaration order.
        """
        if not self.starts_in_background:
            return []
        return [self._result_tool(name) for name in delegates if name in self._coding_agents]

    def result_names(self, delegates: Iterable[str]) -> set[str]:
        """Collect the names reserved for background result tools.

        :param delegates: Delegates declared by the calling agent.
        :returns: Result-tool names reserved by the workers.
        """
        if not self.starts_in_background:
            return set()
        return {f"{name}_result" for name in delegates if name in self._coding_agents}

    def limit(self, tool: FunctionTool) -> FunctionTool:
        """Wrap the SDK tool callback with a shared delegation slot.

        :param tool: Tool being adapted or invoked.
        :returns: Configured SDK tool.
        """
        tool.on_invoke_tool = partial(self._invoke_delegate, tool.on_invoke_tool)
        return tool

    @staticmethod
    async def _invoke_function(
        tool: Tool, context: RunContext, _: ToolContext[Any], raw: str
    ) -> str | list[ToolOutputImage | ToolOutputText]:
        """Validate the SDK arguments and translate the scaffold tool result.

        :param tool: Tool being adapted or invoked.
        :param context: Active invocation or workspace context.
        :param raw: Serialized tool arguments.
        :returns: SDK tool output or validation error text.
        """
        try:
            return _sdk_output(await tool.invoke(context, tool.Arguments.model_validate_json(raw or "{}")))
        except (ToolError, ValidationError) as exc:
            return f"error: {exc}"

    def _coding_tool(self, agent: CodingAgentAdapter) -> FunctionTool:
        """Build the callable SDK tool for a coding worker.

        :param agent: Agent or worker handling the request.
        :returns: Configured SDK tool.
        """
        return FunctionTool(
            name=agent.name,
            description=self._coding_description(agent),
            on_invoke_tool=partial(self._invoke_coding, agent),
            params_json_schema=_schema(BriefArguments),
        )

    def _coding_description(self, agent: CodingAgentAdapter) -> str:
        """Include collection instructions for workers started in the background.

        :param agent: Agent or worker handling the request.
        :returns: Model-visible description.
        """
        if self.starts_in_background:
            return agent.description + f" Starts in the background; collect its result using {agent.name}_result."
        return agent.description

    async def _invoke_coding(self, agent: CodingAgentAdapter, _: ToolContext[Any], raw: str) -> str:
        """Parse the brief and dispatch it to the coding worker.

        :param agent: Agent or worker handling the request.
        :param raw: Serialized tool arguments.
        :returns: Worker result or start status.
        """
        return await self._coding_tasks.run(agent, BriefArguments.model_validate_json(raw).brief)

    def _result_tool(self, name: str) -> FunctionTool:
        """Build the SDK tool that collects a worker’s result.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        return FunctionTool(
            name=f"{name}_result",
            description=f"Check or collect the coding result from {name}.",
            on_invoke_tool=partial(self._invoke_result, name),
            params_json_schema=_schema(CodingResultArguments),
        )

    async def _invoke_result(self, name: str, _: ToolContext[Any], raw: str) -> str:
        """Parse the wait option and collect a coding result.

        :param name: Configured agent, worker or server name.
        :param raw: Serialized tool arguments.
        :returns: Collected output or current status.
        """
        try:
            args = CodingResultArguments.model_validate_json(raw)
        except ValidationError as exc:
            return f"error: {exc}"
        return await self._coding_tasks.collect(name, wait=args.wait, timeout=self._coding_tasks.wait_seconds)

    async def _invoke_delegate(self, invoke: Callable[..., Awaitable[str]], context: ToolContext[Any], raw: str) -> str:
        """Invoke a delegated agent while holding shared capacity.

        :param invoke: Original SDK tool callback.
        :param context: Active invocation or workspace context.
        :param raw: Serialized tool arguments.
        :returns: Output of the delegated tool.
        """
        async with self._delegation.slot():
            return await invoke(context, raw)


def _schema(arguments: type[BaseModel]) -> dict:
    """Build the strict JSON schema sent to the SDK.

    :param arguments: Validated tool argument model.
    :returns: Strict SDK-compatible JSON schema.
    """
    return ensure_strict_json_schema(arguments.model_json_schema())


def _sdk_output(output: ToolOutput) -> str | list[ToolOutputImage | ToolOutputText]:
    """Translate text and image parts into SDK output values.

    :param output: Scaffold tool result.
    :returns: SDK-compatible text or structured parts.
    """
    return [_sdk_part(item) for item in output] if isinstance(output, list) else output


def _sdk_part(item: str | ToolImage) -> ToolOutputImage | ToolOutputText:
    """Encode one scaffold tool output part for the SDK.

    :param item: One text or image output part.
    :returns: SDK text or image value.
    """
    if isinstance(item, ToolImage):
        return ToolOutputImage(image_url="data:image/png;base64," + base64.b64encode(item.png).decode())
    return ToolOutputText(text=item)
