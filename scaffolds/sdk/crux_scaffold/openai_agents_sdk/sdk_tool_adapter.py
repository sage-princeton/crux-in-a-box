"""Adapt scaffold tools to SDK function tools."""

from __future__ import annotations

import base64
from collections.abc import Mapping
from functools import partial
from typing import Any

from agents import FunctionTool
from agents.strict_schema import ensure_strict_json_schema
from agents.tool import ToolOutputImage, ToolOutputText
from agents.tool_context import ToolContext
from pydantic import BaseModel, ValidationError

from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.errors import ToolError
from crux_scaffold.tools import Tool, ToolImage, ToolOutput
from crux_scaffold.workspace import RunContext


class SdkToolAdapter:
    """Adapt scaffold tools to SDK definitions and invocation callbacks."""

    def __init__(self, tools: Mapping[str, Tool], coding_agents: Mapping[str, CodingAgentAdapter]) -> None:
        """Bind the declared tools and coding workers.

        :param tools: Declared tools available in the run.
        :param coding_agents: Declared coding workers by name.
        """
        self.tools = tools
        self._coding_agents = coding_agents

    @property
    def coding_agents(self) -> Mapping[str, CodingAgentAdapter]:
        """Expose the configured coding workers for delegation.

        :returns: Coding workers indexed by name.
        """
        return self._coding_agents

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
