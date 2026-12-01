"""Assemble SDK agents with their configured tools, delegates and MCP servers."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping

from agents import Agent, FunctionTool, RunConfig, RunContextWrapper

from crux_scaffold.coding_agents import CodingAgent
from crux_scaffold.config import AgentConfig, delegation_order
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk.agent_tools import AgentTools
from crux_scaffold.openai_agents_sdk.sdk_resources import SdkResources
from crux_scaffold.openai_agents_sdk.usage_hooks import UsageHooks
from crux_scaffold.tools import Tool
from crux_scaffold.workspace import RunContext


class AgentBuilder:
    """Assemble declared SDK agents in dependency order with their tools and models."""

    def __init__(self, resources: SdkResources, tools: AgentTools, instructions: Callable[[str], str]) -> None:
        """Bind agent declarations to the tool factory and model resources.

        :param resources: Run-scoped model and MCP resources.
        :param tools: Declared tools available in the run.
        :param instructions: Callback providing the instructions for an agent.
        """
        self.resources = resources
        self._tools = tools
        self._instructions_for = instructions
        self.agents: dict[str, Agent] = {}
        self.hooks = UsageHooks(resources.context.usage)

    @property
    def coding_agents(self) -> Mapping[str, CodingAgent]:
        """Expose the configured coding workers for interactive delegation.

        :returns: Coding workers indexed by name.
        """
        return self._tools.coding_agents

    @property
    def tools(self) -> Mapping[str, Tool]:
        """Expose the assembled scaffold tools by name.

        :returns: Scaffold tools indexed by name.
        """
        return self._tools.tools

    def build(
        self,
        run_config: RunConfig,
        *,
        interactive_tool: Callable[[str], FunctionTool] | None = None,
        communication_tools: Callable[[str], list[FunctionTool]] | None = None,
    ) -> None:
        """Construct the declared agents once in delegate dependency order.

        :param run_config: SDK configuration shared by agent runs.
        :param interactive_tool: Optional interactive delegation tool factory.
        :param communication_tools: Optional factory for the interactive mailbox tools.
        """
        if self.agents:
            return
        self._run_config = run_config
        self._interactive_tool = interactive_tool
        self._communication_tools = communication_tools
        self.resources.prepare()
        self._build_agents()

    def function_tool(self, name: str, context: RunContext) -> FunctionTool:
        """Bind a named scaffold tool to a specific run or review context.

        :param name: Configured agent, worker or server name.
        :param context: Active invocation or workspace context.
        :returns: Configured SDK tool.
        """
        return self._tools.function(self.tools[name], context)

    def check_result_names(self, names: set[str]) -> None:
        """Reject collisions between declared names and generated delegate tools.

        :param names: Names to check against generated tool names.
        :raises InvalidDropInError: If the run configuration cannot satisfy this operation.
        """
        if self._interactive_tool:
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
        delegates = (name for spec in self.resources.drop_in.config.agents.values() for name in spec.delegates)
        if collisions := sorted(self._tools.result_names(delegates) & names):
            raise InvalidDropInError(f"Background coding result tool name collision: {', '.join(collisions)}")

    def describe(self) -> list[str]:
        """List the provider, tools and MCP servers available to each agent.

        :returns: One provider line followed by a line for each agent.
        """
        provider = self.resources.model_provider
        return [f"model provider {provider.type} ({provider.api})", *map(self._describe_agent, self.agents)]

    def _build_agents(self) -> None:
        """Validate generated tool names and build agents after their delegates."""
        config = self.resources.drop_in.config
        if self._interactive_tool or self._tools.starts_in_background:
            self.check_result_names(set(self.tools) | set(config.agents) | set(config.coding_agents))
        for name in delegation_order(config.agents):
            self.agents[name] = self._agent(name)

    def _agent(self, name: str) -> Agent:
        """Construct a single SDK agent from its declared settings.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK agent.
        """
        spec = self._spec(name)
        return Agent(
            name=name,
            instructions=self._instructions,
            tools=[*self._agent_tools(name)],
            mcp_servers=[self.resources.servers[server] for server in spec.mcp_servers],
            model=self.resources.connection.model(name),
            model_settings=self.resources.connection.settings(),
        )

    def _agent_tools(self, name: str) -> list[FunctionTool]:
        """Assemble scaffold tools, delegates and result tools in declaration order.

        :param name: Configured agent, worker or server name.
        :returns: SDK tools available to the agent.
        """
        spec = self._spec(name)
        tools = [self.function_tool(tool, self.resources.context) for tool in spec.tools]
        tools.extend(self._delegate(delegate) for delegate in spec.delegates)
        if self._communication_tools:
            return tools + self._communication_tools(name)
        return tools + self._tools.results(spec.delegates)

    def _delegate(self, name: str) -> FunctionTool:
        """Select the appropriate tool for an SDK delegate or coding worker.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        if self._interactive_tool:
            return self._interactive_tool(name)
        if name not in self.resources.drop_in.config.agents:
            return self._tools.coding(name)
        return self._tools.limit(self._agent_delegate(name))

    def _agent_delegate(self, name: str) -> FunctionTool:
        """Expose a previously assembled agent as a delegate tool.

        :param name: Configured agent, worker or server name.
        :returns: Configured SDK tool.
        """
        spec = self._spec(name)
        return self.agents[name].as_tool(
            tool_name=name,
            tool_description=spec.description,
            max_turns=sys.maxsize if spec.max_turns == "unlimited" else spec.max_turns,
            hooks=self.hooks,
            run_config=self._run_config,
        )

    def _instructions(self, _context: RunContextWrapper, agent: Agent) -> str:
        """Load the assembled instructions for the active agent.

        :param _context: SDK invocation context.
        :param agent: Agent or worker handling the request.
        :returns: Instructions for the named agent.
        """
        return self._instructions_for(agent.name)

    def _spec(self, name: str) -> AgentConfig:
        """Look up the configuration for a declared agent.

        :param name: Configured agent, worker or server name.
        :returns: Configuration for the named agent.
        """
        return self.resources.drop_in.config.agents[name]

    def _describe_agent(self, name: str) -> str:
        """List the agent’s effective tool names and configured MCP servers.

        :param name: Configured agent, worker or server name.
        :returns: A summary of the agent’s tool and MCP bindings.
        """
        tools = ", ".join(tool.name for tool in self.agents[name].tools)
        servers = ", ".join(self._spec(name).mcp_servers)
        return f"{name}: tools [{tools}] mcp [{servers}]"
