"""Execute fresh rubric-and-evidence assignments for judgment gates."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import partial

from agents import Agent, RunConfig
from openai import BadRequestError

from crux_scaffold.conversation import Conversation
from crux_scaffold.errors import ModelRequestError
from crux_scaffold.openai_agents_sdk.custom_agent import CustomAgent, sdk_workflow
from crux_scaffold.openai_agents_sdk.model_connection import ModelConnection
from crux_scaffold.openai_agents_sdk.sdk_tool_adapter import SdkToolAdapter
from crux_scaffold.openai_agents_sdk.usage_hooks import UsageHooks
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.tools import Tool, validate_review_tools
from crux_scaffold.workspace import ReviewWorkspace, RunContext


@dataclass(frozen=True)
class IsolatedReviewer:
    """Bind run accounting and provider settings for independent gate reviews."""

    context: RunContext
    connection: ModelConnection
    tools: Mapping[str, Tool]

    async def judge(
        self,
        name: str,
        rubric: str,
        evidence: str,
        *,
        tools: list[str],
        max_turns: int | None,
        review_workspace: ReviewWorkspace | None = None,
        model: str | None = None,
    ) -> Verdict:
        """Run one reviewer with its own evidence, tools and structured verdict.

        :param name: Gate name for accounting.
        :param rubric: Review instructions.
        :param evidence: Initial review input.
        :param tools: Ordered grants for this review.
        :param max_turns: Maximum calls, or unlimited.
        :param review_workspace: Immutable aliased artifacts for a blind review.
        :param model: Panel member's assigned model, or the configured default.
        :returns: Structured verdict, including feedback on turn exhaustion.
        :raises ModelRequestError: The provider rejects the review request.
        """
        ctx = self.context
        grants = [self.tools[key] for key in tools]
        if review_workspace is not None:
            validate_review_tools(grants)
            ctx = replace(ctx, workspace=review_workspace)
        label = f"judge:{name}"
        sdk_agent = Agent(
            name="judge" if review_workspace is not None else label,
            instructions=rubric,
            output_type=Verdict,
            model=self.connection.model("judge", model),
            model_settings=self.connection.settings(),
            tools=[SdkToolAdapter.function(tool, ctx) for tool in grants],
        )
        reviewer = CustomAgent(
            sdk_agent,
            (),
            max_turns,
            lambda _name, _conversation: ctx,
            UsageHooks(ctx.usage, label),
            RunConfig(call_model_input_filter=partial(self.connection.select_cache_input, model=model or ctx.model)),
        )
        try:
            with sdk_workflow(label):
                outcome = await reviewer.run(Conversation(None, evidence))
        except BadRequestError:
            raise ModelRequestError from None
        if outcome.completed:
            return Verdict.model_validate_json(outcome.final_output)
        return Verdict(
            passed=False,
            feedback=f"The judge ran out of turns ({max_turns}) before reaching a verdict.",
            next_prompt=None,
        )
