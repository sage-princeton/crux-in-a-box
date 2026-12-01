"""Command for the scaffold runtime."""

from __future__ import annotations

from crux_scaffold.tools.arguments import Arguments
from crux_scaffold.tools.command_options import CommandOptions
from crux_scaffold.tools.registry import TOOLS
from crux_scaffold.tools.tool import Tool
from crux_scaffold.workspace import RunContext


@TOOLS.register
class Command(Tool):
    """A fixed command exposed as a no-argument tool, so a drop-in can declare checks without code."""

    type_name = "command"
    Options = CommandOptions

    @property
    # docstr-coverage:excused `TODO(AE-392): document description.`
    def description(self) -> str:  # type: ignore[override]
        return self.options.description  # type: ignore[attr-defined]  # TODO(AE-394)

    # docstr-coverage:excused `TODO(AE-392): document invoke.`
    async def invoke(self, ctx: RunContext, args: Arguments) -> str:
        return await ctx.workspace.run_shell_async(self.options.command, self.options.timeout_seconds)  # type: ignore[attr-defined]  # TODO(AE-394)
