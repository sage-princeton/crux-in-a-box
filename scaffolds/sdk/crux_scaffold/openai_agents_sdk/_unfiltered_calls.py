"""Access to raw MCP results for steering delivery."""

from __future__ import annotations

from typing import Any

from agents.mcp import MCPServerStdio
from mcp.types import CallToolResult


class _UnfilteredCalls:
    """Steering's own reads and posts. Thread scans need every page and cursor; Steering applies `after_ts` itself."""

    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, server: MCPServerStdio) -> None:  # noqa: DOC101, DOC103  # TODO(AE-392)
        self.server = server

    # docstr-coverage:excused `TODO(AE-392): document call_tool.`
    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> CallToolResult:
        return await MCPServerStdio.call_tool(self.server, tool_name, arguments)
