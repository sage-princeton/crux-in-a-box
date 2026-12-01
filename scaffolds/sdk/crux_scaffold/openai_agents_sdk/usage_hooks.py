"""Run hooks for recording model usage."""

from __future__ import annotations

from agents import (
    Agent,
    RunContextWrapper,
    RunHooks,
)
from agents.items import ModelResponse

from crux_scaffold.usage import UsageLedger


# docstr-coverage:excused `TODO(AE-392): document UsageHooks.`
class UsageHooks(RunHooks):
    # docstr-coverage:excused `TODO(AE-392): document __init__.`
    def __init__(self, ledger: UsageLedger, source: str | None = None) -> None:
        self.ledger = ledger
        self.source = source

    # docstr-coverage:excused `TODO(AE-392): document on_llm_end.`
    async def on_llm_end(self, context: RunContextWrapper, agent: Agent, response: ModelResponse) -> None:
        usage = response.usage
        self.ledger.add(
            self.source or agent.name,
            usage.input_tokens,
            usage.output_tokens,
            cached_input_tokens=usage.input_tokens_details.cached_tokens,
            cache_write_input_tokens=usage.input_tokens_details.cache_write_tokens,
            reasoning_output_tokens=usage.output_tokens_details.reasoning_tokens,
        )
