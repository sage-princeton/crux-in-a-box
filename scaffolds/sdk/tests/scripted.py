"""Scripted test doubles for the real agent runtime: models that replay outputs, and a coding agent that
writes declared files."""

import asyncio
import json
import os
import signal
from collections.abc import Callable

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tracing import response_span
from agents.usage import Usage
from openai.types.responses import (
    Response,
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
    ResponseUsage,
)
from openai.types.responses.response_usage import InputTokensDetails, OutputTokensDetails
from pydantic import Field

from crux_scaffold.coding_agents import CODING_AGENTS, CodingAgent, CodingAgentOptions, CodingResult
from crux_scaffold.usage import TokenUsage
from crux_scaffold.workspace import RunContext


# docstr-coverage:excused `TODO(AE-397): document current_task.`
def current_task(brief: str) -> str:
    return brief.rsplit("\n\n# Current task\n\n", 1)[-1]


# docstr-coverage:excused `TODO(AE-397): document call.`
def call(name: str, arguments: dict, call_id: str) -> ResponseFunctionToolCall:
    return ResponseFunctionToolCall(
        arguments=json.dumps(arguments),
        call_id=call_id,
        name=name,
        type="function_call",
        id=f"fc_{call_id}",
        status="completed",
    )


# docstr-coverage:excused `TODO(AE-397): document say.`
def say(text: str) -> ResponseOutputMessage:
    return ResponseOutputMessage(
        id="msg_1",
        role="assistant",
        status="completed",
        type="message",
        content=[ResponseOutputText(annotations=[], text=text, type="output_text")],
    )


class ScriptedModel(Model):
    """Replays scripted model outputs and records what the model was sent. Like the real Responses model, it traces
    each call as a response span."""

    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(self, *turns):  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC106  # TODO(AE-397, AE-398)
        self.turns = list(turns)
        self.instructions: list = []
        self.inputs: list = []

    # docstr-coverage:excused `TODO(AE-397): document get_response.`
    async def get_response(self, system_instructions, input, *args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        self.instructions.append(system_instructions)
        self.inputs.append(input)
        if not self.turns:
            raise AssertionError("ScriptedModel ran out of scripted turns")
        turn = self.turns.pop(0)
        output = turn if isinstance(turn, list) else [turn]
        with response_span() as span:
            span.span_data.input = input
            span.span_data.response = Response(
                id="resp_scripted",
                created_at=0,
                model="scripted",
                object="response",
                output=output,
                instructions=system_instructions,
                parallel_tool_calls=True,
                tool_choice="auto",
                tools=[],
                usage=ResponseUsage(
                    input_tokens=10,
                    output_tokens=5,
                    total_tokens=15,
                    input_tokens_details=InputTokensDetails(cached_tokens=0, cache_write_tokens=0),
                    output_tokens_details=OutputTokensDetails(reasoning_tokens=0),
                ),
            )
        return ModelResponse(
            output=output, response_id=None, usage=Usage(requests=1, input_tokens=10, output_tokens=5, total_tokens=15)
        )

    # docstr-coverage:excused `TODO(AE-397): document stream_response.`
    def stream_response(self, *args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        raise NotImplementedError


class StoppedModel(ScriptedModel):
    """The scaffold is stopped, as by `systemctl stop`, while the model is answering."""

    # docstr-coverage:excused `TODO(AE-397): document get_response.`
    async def get_response(self, *args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(30)


# docstr-coverage:excused `TODO(AE-397): document ScriptedCodingOptions.`
class ScriptedCodingOptions(CodingAgentOptions):
    writes: dict[str, str] = Field(default_factory=dict)
    response: str = "done"


@CODING_AGENTS.register
class ScriptedCodingAgent(CodingAgent):
    """Writes its declared files and returns its declared response; records every brief."""

    type_name = "scripted"
    Options = ScriptedCodingOptions

    # docstr-coverage:excused `TODO(AE-397): document __init__.`
    def __init__(  # noqa: DOC101, DOC103  # TODO(AE-397)
        self,
        name: str,
        options: ScriptedCodingOptions,
        *,
        developer_instructions: str | Callable[[], str] = "",
        research_context: Callable[[], str] = lambda: "",
        system_prompt: str = "",
    ) -> None:
        super().__init__(
            name,
            options,
            developer_instructions=developer_instructions,
            research_context=research_context,
            system_prompt=system_prompt,
        )
        self.briefs: list[str] = []
        self.instructions: list[str] = []

    # docstr-coverage:excused `TODO(AE-397): document execute.`
    async def execute(self, brief: str, ctx: RunContext) -> CodingResult:
        if self.mailbox:
            messages = self.mailbox.pending()
            if messages:
                brief += "\n\n" + json.dumps([message.model_dump(mode="json") for message in messages])
                self.mailbox.store.delivered([message.id for message in messages])
        self.briefs.append(brief)
        self.instructions.append(self.developer_instructions)
        for rel, content in self.options.writes.items():  # type: ignore[attr-defined]  # TODO(AE-399)
            ctx.workspace.write_file(rel, content)
        previous = self.usage_so_far if self.mailbox else TokenUsage()
        return CodingResult(
            completed=True,
            final_response=self.options.response,  # type: ignore[attr-defined]  # TODO(AE-399)
            usage=TokenUsage(
                requests=1, input_tokens=previous.input_tokens + 100, output_tokens=previous.output_tokens + 50
            ),
        )


def tool_outputs(model_input) -> list[str]:  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC106, DOC107, DOC201  # TODO(AE-397, AE-398)
    """The tool results in what a scripted model was sent."""
    return [
        item["output"] for item in model_input if isinstance(item, dict) and item.get("type") == "function_call_output"
    ]
