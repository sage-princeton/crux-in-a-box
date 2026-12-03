"""Immutable capabilities resolved from SDK and native agent declarations."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.components import CountLimit, Options
from crux_scaffold.config import AgentConfig


class CustomAgentConfig(Options):
    """The ordered grants and execution limit of a configured SDK participant."""

    kind: Literal["custom"] = "custom"
    description: str
    tools: tuple[str, ...]
    delegates: tuple[str, ...]
    mcp_servers: tuple[str, ...]
    max_turns: CountLimit


class CodingAgentConfig(Options):
    """A registered native harness with its own tools and model connection."""

    kind: Literal["coding"] = "coding"
    description: str
    harness: str
    options: Options
    delegates: tuple[()] = ()
    tools: tuple[()] = ()


def configured_agents(
    custom_agents: Mapping[str, AgentConfig], coding_agents: Mapping[str, CodingAgentAdapter]
) -> Mapping[str, CustomAgentConfig | CodingAgentConfig]:
    """Freeze the grants after the drop-in and native extension options validate.

    :param custom_agents: SDK declarations indexed by configured name.
    :param coding_agents: Native harnesses constructed from their registered options.
    :returns: A read-only inventory of configured capabilities.
    """
    configured: dict[str, CustomAgentConfig | CodingAgentConfig] = {
        name: CustomAgentConfig(
            description=spec.description,
            tools=tuple(spec.tools),
            delegates=tuple(spec.delegates),
            mcp_servers=tuple(spec.mcp_servers),
            max_turns=spec.max_turns,
        )
        for name, spec in custom_agents.items()
    }
    configured.update(
        {
            name: CodingAgentConfig(
                description=coding_agent.description, harness=coding_agent.type_name, options=coding_agent.options
            )
            for name, coding_agent in coding_agents.items()
        }
    )
    return MappingProxyType(configured)
