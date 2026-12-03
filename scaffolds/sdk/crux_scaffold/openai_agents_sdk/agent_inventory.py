"""Create and retain SDK agents with their configured tools, delegates and MCP servers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType

from agents import Agent, FunctionTool, RunConfig, RunContextWrapper

from crux_scaffold.agent import Agent as Participant
from crux_scaffold.coding_agent import CodingAgent
from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.components import count_limit
from crux_scaffold.config import delegation_order
from crux_scaffold.configured_agent import CustomAgentConfig, configured_agents
from crux_scaffold.conversation import Conversation
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk.agent_context import AgentContext
from crux_scaffold.openai_agents_sdk.custom_agent import CustomAgent
from crux_scaffold.openai_agents_sdk.scaffold_connection_manager import ScaffoldConnectionManager
from crux_scaffold.openai_agents_sdk.sdk_tool_adapter import SdkToolAdapter
from crux_scaffold.openai_agents_sdk.usage_hooks import UsageHooks
from crux_scaffold.tools import Tool
from crux_scaffold.workspace import RunContext


class AgentInventory:
    """Own the declared SDK agents, constructed in delegate dependency order."""

    def __init__(
        self, connections: ScaffoldConnectionManager, tool_adapter: SdkToolAdapter, instructions: Callable[[str], str]
    ) -> None:
        """Bind agent declarations to the tool factory and model connections.

        :param connections: Run-scoped model and MCP connections.
        :param tool_adapter: Adapter for declared tools and coding workers.
        :param instructions: Callback providing the instructions for an agent.
        """
        self.connections = connections
        self._tool_adapter = tool_adapter
        self._instructions_for = instructions
        self.configurations = configured_agents(connections.drop_in.config.agents, tool_adapter.coding_agents)
        self._participants: dict[str, Participant] = {
            name: CodingAgent(adapter, connections.context) for name, adapter in tool_adapter.coding_agents.items()
        }
        self.agents: dict[str, Agent] = {}
        self.hooks = UsageHooks(connections.context.usage)

    def __getitem__(self, name: str) -> Participant:
        """Look up an executable participant.

        :param name: Configured participant identity.
        :returns: Its scaffold-facing agent.
        """
        return self._participants[name]

    @property
    def coding_agents(self) -> Mapping[str, CodingAgentAdapter]:
        """Expose the configured coding workers for interactive delegation.

        :returns: Coding workers indexed by name.
        """
        return self._tool_adapter.coding_agents

    @property
    def tools(self) -> Mapping[str, Tool]:
        """Expose the assembled scaffold tools by name.

        :returns: Scaffold tools indexed by name.
        """
        return self._tool_adapter.tools

    def permitted_tools(self, name: str) -> Mapping[str, Tool]:
        """Select a participant's shared tool instances in declaration order.

        :param name: Configured participant.
        :returns: Its read-only scaffold tool bindings.
        """
        return MappingProxyType({key: self.tools[key] for key in self.configurations[name].tools})

    def build(
        self,
        run_config: RunConfig,
        context_for: Callable[[str, Conversation], AgentContext],
        orchestrator_turns: int | None,
        *,
        communication_tools: Callable[[str], list[FunctionTool]] | None = None,
    ) -> None:
        """Construct the declared agents once in delegate dependency order.

        :param run_config: SDK configuration shared by agent runs.
        :param context_for: Bind a fresh or resumed SDK conversation.
        :param orchestrator_turns: Workflow execution limit.
        :param communication_tools: Optional factory for the interactive mailbox tools.
        """
        if self.agents:
            return
        self._run_config = run_config
        self._communication_tools = communication_tools
        self.connections.prepare()
        self._build_agents(context_for, orchestrator_turns)

    def function_tool(self, name: str, context: RunContext) -> FunctionTool:
        """Bind a named scaffold tool to a specific run or review context.

        :param name: Configured agent, worker or server name.
        :param context: Active invocation or workspace context.
        :returns: Configured SDK tool.
        """
        return self._tool_adapter.function(self.tools[name], context)

    def check_result_names(self, names: set[str]) -> None:
        """Reject collisions between declared names and generated delegate tools.

        :param names: Names to check against generated tool names.
        :raises InvalidDropInError: If the run configuration cannot satisfy this operation.
        """
        if self._communication_tools:
            generated = {
                "send_message",
                "interrupt_delegate",
                "request_progress",
                "delegate_inbox",
                "ask_pi",
                "report_progress",
            }
            if collisions := sorted(generated & names):
                raise InvalidDropInError(f"Background coding result tool name collision: {', '.join(collisions)}")
            return
        delegates = (name for spec in self.connections.drop_in.config.agents.values() for name in spec.delegates)
        if collisions := sorted(self._tool_adapter.result_names(delegates) & names):
            raise InvalidDropInError(f"Background coding result tool name collision: {', '.join(collisions)}")

    def describe(self) -> list[str]:
        """List the provider, tools and MCP servers available to each agent.

        :returns: One provider line followed by a line for each agent.
        """
        provider = self.connections.model_provider
        return [f"model provider {provider.type} ({provider.api})", *map(self._describe_agent, self.agents)]

    def _build_agents(
        self, context_for: Callable[[str, Conversation], AgentContext], orchestrator_turns: int | None
    ) -> None:
        """Build participants after their delegates.

        :param context_for: Bind per-execution history and input preparation.
        :param orchestrator_turns: Workflow execution limit.
        """
        config = self.connections.drop_in.config
        if self._communication_tools or self._tool_adapter.starts_in_background:
            self.check_result_names(set(self.tools) | set(config.agents) | set(config.coding_agents))
        for name in delegation_order(config.agents):
            sdk_agent = self.create_agent(name, self.connections, self._agent_tools(name), self._instructions)
            self.agents[name] = sdk_agent
            spec = self._spec(name)
            max_turns = orchestrator_turns if name == config.orchestrator else count_limit(spec.max_turns)
            self._participants[name] = CustomAgent(
                sdk_agent, spec.delegates, max_turns, context_for, self.hooks, self._run_config
            )

    @staticmethod
    def create_agent(
        name: str,
        connections: ScaffoldConnectionManager,
        tools: list[FunctionTool],
        instructions: str | Callable[[RunContextWrapper, Agent], str],
    ) -> Agent:
        """Construct an SDK agent without adding it to an inventory.

        :param name: Declared agent name.
        :param connections: Prepared model and MCP connections for the run.
        :param tools: Permitted SDK tools in their configured order.
        :param instructions: Static instructions or a per-invocation callback.
        :returns: Configured SDK agent.
        """
        spec = connections.drop_in.config.agents[name]
        return Agent(
            name=name,
            instructions=instructions,
            tools=[*tools],
            mcp_servers=[connections.servers[server] for server in spec.mcp_servers],
            model=connections.connection.model(name),
            model_settings=connections.connection.settings(),
        )

    def _agent_tools(self, name: str) -> list[FunctionTool]:
        """Assemble scaffold tools, delegates and result tools in declaration order.

        :param name: Configured agent, worker or server name.
        :returns: SDK tools available to the agent.
        """
        spec = self._spec(name)
        tools = [
            self._tool_adapter.function(tool, self.connections.context) for tool in self.permitted_tools(name).values()
        ]
        if self._communication_tools:
            return tools + self._communication_tools(name)
        tools.extend(self._delegate(delegate) for delegate in spec.delegates)
        return tools + self._tool_adapter.results(spec.delegates)

    def _delegate(self, name: str) -> FunctionTool:
        """Select the appropriate tool for an SDK delegate or coding worker.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        if self.configurations[name].kind == "coding":
            return self._tool_adapter.coding(name)
        return self._tool_adapter.limit(self._agent_delegate(name))

    def _agent_delegate(self, name: str) -> FunctionTool:
        """Expose a previously assembled agent as a delegate tool.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        participant = self[name]
        assert isinstance(participant, CustomAgent)
        return participant.as_tool(self.configurations[name].description)

    def _instructions(self, _context: RunContextWrapper, agent: Agent) -> str:
        """Load the assembled instructions for the active agent.

        :param _context: SDK invocation context.
        :param agent: Agent or worker handling the request.
        :returns: Instructions for the named agent.
        """
        return self._instructions_for(agent.name)

    def _spec(self, name: str) -> CustomAgentConfig:
        """Look up the configuration for a declared agent.

        :param name: Configured agent, worker or server name.
        :returns: Configuration for the named agent.
        """
        spec = self.configurations[name]
        assert isinstance(spec, CustomAgentConfig)
        return spec

    def _describe_agent(self, name: str) -> str:
        """List the agent’s effective tool names and configured MCP servers.

        :param name: Configured agent, worker or server name.
        :returns: A summary of the agent’s tool and MCP bindings.
        """
        tools = ", ".join(tool.name for tool in self.agents[name].tools)
        servers = ", ".join(self._spec(name).mcp_servers)
        return f"{name}: tools [{tools}] mcp [{servers}]"
