"""Budget status for the scaffold runtime."""

from __future__ import annotations

from crux_scaffold.tools.arguments import Arguments
from crux_scaffold.tools.registry import TOOLS
from crux_scaffold.tools.tool import Tool
from crux_scaffold.workspace import RunContext


@TOOLS.register
# docstr-coverage:excused `TODO(AE-392): document BudgetStatus.`
class BudgetStatus(Tool):
    type_name = "budget_status"
    description = "Refresh the run's token, dollar, time and external resource usage against its budgets."

    # docstr-coverage:excused `TODO(AE-392): document invoke.`
    async def invoke(self, ctx: RunContext, args: Arguments) -> str:
        return await ctx.budget_status(force=True)
