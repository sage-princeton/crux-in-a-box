"""Immutable capabilities resolved from SDK and native agent declarations."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

from crux_scaffold.coding_agents import CodingAgent
from crux_scaffold.components import CountLimit, Options
from crux_scaffold.config import AgentConfig


class SdkAgentConfig(Options):
    """The ordered grants and execution limit of a configured SDK participant."""

    kind: Literal["sdk"] = "sdk"
    description: str
    tools: tuple[str, ...]
    delegates: tuple[str, ...]
    mcp_servers: tuple[str, ...]
    max_turns: CountLimit


class NativeAgentConfig(Options):
    """A registered native harness with its own tools and model connection."""

    kind: Literal["native"] = "native"
    description: str
    harness: str
    options: Options
    delegates: tuple[()] = ()
    tools: tuple[()] = ()


def configured_agents(
    agents: Mapping[str, AgentConfig], workers: Mapping[str, CodingAgent]
) -> Mapping[str, SdkAgentConfig | NativeAgentConfig]:
    """Freeze the grants after the drop-in and native extension options validate.

    :param agents: SDK declarations indexed by configured name.
    :param workers: Native harnesses constructed from their registered options.
    :returns: A read-only inventory of configured capabilities.
    """
    configured: dict[str, SdkAgentConfig | NativeAgentConfig] = {
        name: SdkAgentConfig(
            description=spec.description,
            tools=tuple(spec.tools),
            delegates=tuple(spec.delegates),
            mcp_servers=tuple(spec.mcp_servers),
            max_turns=spec.max_turns,
        )
        for name, spec in agents.items()
    }
    configured.update(
        {
            name: NativeAgentConfig(description=worker.description, harness=worker.type_name, options=worker.options)
            for name, worker in workers.items()
        }
    )
    return MappingProxyType(configured)
