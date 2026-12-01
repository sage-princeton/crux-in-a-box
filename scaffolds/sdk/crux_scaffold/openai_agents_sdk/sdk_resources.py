"""Manage the run’s model client, MCP servers and steering transport."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AsyncExitStack

from agents.mcp import MCPServerStdio
from agents.mcp.server import MCPServerStdioParams

from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk._steering_server import _SteeringServer
from crux_scaffold.openai_agents_sdk._unfiltered_calls import _UnfilteredCalls
from crux_scaffold.openai_agents_sdk.model_connection import ModelConnection
from crux_scaffold.openai_agents_sdk.model_provider_options import ModelProviderOptions
from crux_scaffold.steering import Steering
from crux_scaffold.workspace import RunContext

_STARTUP_FAILURE = (
    "startup_failed: check the steering MCP server, credentials, scopes and required tools; "
    "restart with the same state directory"
)


class SdkResources:
    """Own the model client, MCP connections and steering startup cleanup."""

    def __init__(self, drop_in: DropInDirectory, context: RunContext, connection: ModelConnection) -> None:
        """Keep this run’s MCP server inventory and own its asynchronous cleanup stack.

        :param drop_in: Validated run directory and configuration.
        :param context: Active invocation or workspace context.
        :param connection: Model connection for this run.
        """
        self.drop_in = drop_in
        self.context = context
        self.connection = connection
        self.servers: dict[str, MCPServerStdio] = {}
        self._stack = AsyncExitStack()

    @property
    def model_provider(self) -> ModelProviderOptions:
        """Expose the provider configuration for this run.

        :returns: Validated provider settings.
        """
        return self.connection.model_provider

    def prepare(self) -> None:
        """Prepare model and MCP adapters used to construct the agents."""
        self.connection.prepare()
        if not self.servers:
            self.servers = {name: self._server(name) for name in sorted(self._used_servers())}

    async def open(self, check_names: Callable[[set[str]], None] | None, *, escalate: bool) -> None:
        """Connect declared servers and bind the steering transport.

        :param check_names: Optional validator for advertised MCP tool names.
        :param escalate: Whether the run can post escalation messages.
        """
        if self.connection.client:
            await self._stack.enter_async_context(self.connection.client)
        for server in self.servers.values():
            await self._connect(server, check_names)
        await self._bind_steering(escalate)

    async def close(self) -> None:
        """Close all resources entered by this run in reverse order."""
        await self._stack.aclose()

    def startup_failed(self, exc: BaseException) -> None:
        """Persist a steering startup failure and translate transport exceptions.

        :param exc: Exception raised during resource startup.
        :raises InvalidDropInError: If the run configuration cannot satisfy this operation.
        """
        if (steering := self.context.steering) and isinstance(exc, Exception):
            self._record_startup_failure(steering)
            if not isinstance(exc, InvalidDropInError):
                raise InvalidDropInError(_STARTUP_FAILURE) from None

    def _used_servers(self) -> set[str]:
        """Collect the MCP servers used by declared agents and steering.

        :returns: Names of required MCP servers.
        """
        used = {server for agent in self.drop_in.config.agents.values() for server in agent.mcp_servers}
        if self.context.steering:
            used.add(self.context.steering.options.server)
        return used

    def _server(self, name: str) -> MCPServerStdio:
        """Construct the appropriate MCP adapter for a declared server.

        :param name: Configured agent, worker or server name.
        :returns: Configured MCP server.
        """
        steering = self.context.steering
        spec = self.drop_in.config.mcp_servers[name]
        params: MCPServerStdioParams = {
            "command": spec.command,
            "args": spec.args,
            "env": spec.resolved_env(name, self.context.env),
        }
        if steering and name == steering.options.server:
            return _SteeringServer(
                after_ts=steering.options.after_ts,
                params=params,
                name=name,
                cache_tools_list=True,
                client_session_timeout_seconds=spec.timeout_seconds,
                max_retry_attempts=0,
            )
        return MCPServerStdio(
            params=params,
            name=name,
            cache_tools_list=True,
            client_session_timeout_seconds=spec.timeout_seconds,
            max_retry_attempts=0,
        )

    async def _connect(self, server: MCPServerStdio, check_names: Callable[[set[str]], None] | None) -> None:
        """Enter an MCP connection and validate its advertised tool names.

        :param server: MCP server to connect.
        :param check_names: Optional validator for advertised MCP tool names.
        """
        await self._stack.enter_async_context(server)
        if check_names:
            check_names({tool.name for tool in await server.list_tools()})

    async def _bind_steering(self, escalate: bool) -> None:
        """Attach the raw transport to the run’s steering controller and check its tools.

        :param escalate: Whether the run can post escalation messages.
        """
        if not (steering := self.context.steering):
            return
        server = self.servers[steering.options.server]
        steering.transport = _UnfilteredCalls(server)
        available = {tool.name for tool in await server.list_tools()}
        self._validate_steering(available, steering.options.thread_ts, escalate)

    def _required_steering_tools(self, thread_ts: str | None, escalate: bool) -> set[str]:
        """Select the operations required by the configured steering channel.

        :param thread_ts: Configured message thread, if any.
        :param escalate: Whether the run can post escalation messages.
        :returns: Required MCP tool names.
        """
        required = {"conversations_replies" if thread_ts else "conversations_history"}
        if escalate:
            required.add("conversations_add_message")
        return required

    def _validate_steering(self, available: set[str], thread_ts: str | None, escalate: bool) -> None:
        """Check the MCP inventory against the configured steering channel.

        :param available: Tool names advertised by the server.
        :param thread_ts: Configured message thread, if any.
        :param escalate: Whether the run can post escalation messages.
        :raises InvalidDropInError: If the run configuration cannot satisfy this operation.
        """
        if missing := self._required_steering_tools(thread_ts, escalate) - available:
            raise InvalidDropInError(f"steering MCP server is missing tools: {', '.join(sorted(missing))}")

    def _record_startup_failure(self, steering: Steering) -> None:
        """Persist the failed steering status and record a startup event.

        :param steering: Steering controller for this run.
        """
        steering.state["status"] = _STARTUP_FAILURE
        steering.save()
        steering.event("startup_failed", status=_STARTUP_FAILURE)
