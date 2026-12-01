"""The toolkit: tools agents can call. A tool is a Component with typed Arguments; built-ins live here and a
drop-in directory adds its own by registering Tool subclasses with TOOLS."""

from __future__ import annotations

from abc import abstractmethod
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from typing import ClassVar

import pypdfium2 as pdfium
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from crux_scaffold.components import Component, Options, Registry
from crux_scaffold.errors import InvalidDropInError, ToolError
from crux_scaffold.steering import Escalation
from crux_scaffold.workspace import JOBS_DIR, MAX_OUTPUT_CHARS, RunContext


@dataclass(frozen=True)
class ToolImage:
    """PNG image bytes, translated by the runtime into model-visible image content."""

    png: bytes


type ToolOutput = str | list[str | ToolImage]


class Arguments(BaseModel):
    """The JSON arguments a model passes to a tool."""

    model_config = ConfigDict(extra="forbid")


class Tool(Component):
    """A function the agents call. `description` and `Arguments` are what the model sees."""

    description: ClassVar[str]
    Arguments: ClassVar[type[Arguments]] = Arguments

    @abstractmethod
    async def invoke(self, ctx: RunContext, args: Arguments) -> ToolOutput:
        """Return text for the model. Raise ToolError for mistakes the model should correct."""


TOOLS: Registry[Tool] = Registry("tool")


class PathArguments(Arguments):
    path: str = Field(description="Path relative to the workspace root; '.' is the root.")


@TOOLS.register
class ReadFile(Tool):
    type_name = "read_file"
    description = "Read a UTF-8 text file in the workspace."
    Arguments = PathArguments

    async def invoke(self, ctx: RunContext, args: PathArguments) -> str:
        return ctx.workspace.read_file(args.path)


class WriteArguments(PathArguments):
    content: str = Field(description="The complete new file content.")


@TOOLS.register
class WriteFile(Tool):
    type_name = "write_file"
    description = "Create or overwrite a UTF-8 text file in the workspace, creating parent directories."
    Arguments = WriteArguments

    async def invoke(self, ctx: RunContext, args: WriteArguments) -> str:
        return ctx.workspace.write_file(args.path, args.content)


@TOOLS.register
class ListFiles(Tool):
    type_name = "list_files"
    description = "List files under a workspace directory, recursively."
    Arguments = PathArguments

    async def invoke(self, ctx: RunContext, args: PathArguments) -> str:
        return ctx.workspace.list_files(args.path)


class PdfArguments(PathArguments):
    page: int = Field(ge=1, description="The PDF page to extract and render, starting at 1.")


@TOOLS.register
class ReadPdf(Tool):
    type_name = "read_pdf"
    description = "Read one PDF page as extracted text and an image, including figures. Reports the page count."
    Arguments = PdfArguments

    async def invoke(self, ctx: RunContext, args: PdfArguments) -> ToolOutput:
        content = ctx.workspace.read_bytes(args.path)
        try:
            with pdfium.PdfDocument(content) as document:
                if args.page > len(document):
                    raise ToolError(f"PDF page must be between 1 and {len(document)}")
                with closing(document[args.page - 1]) as page:
                    with closing(page.get_textpage()) as textpage:
                        text = textpage.get_text_bounded()[:MAX_OUTPUT_CHARS]
                    width, height = page.get_size()
                    with (
                        closing(page.render(scale=min(2, 1600 / max(width, height)))) as bitmap,
                        bitmap.to_pil() as image,
                    ):
                        buffer = BytesIO()
                        # Page images accumulate in a conversation and providers cap request size (Google AI
                        # Studio: 20 MB, about 26 RGB pages). A 256-colour palette keeps text sharp and figure
                        # colours, at about a quarter of an RGB PNG's size.
                        image.convert("RGB").quantize(colors=256, method=Image.Quantize.FASTOCTREE).save(
                            buffer, format="PNG", optimize=True
                        )
                    return [f"Page {args.page} of {len(document)}\n{text}", ToolImage(buffer.getvalue())]
        except (pdfium.PdfiumError, ValueError, OSError) as exc:
            if isinstance(exc, ToolError):
                raise
            raise ToolError("cannot read PDF page") from None


def validate_review_tools(tools: list[Tool]) -> None:
    if any(type(tool) not in (ReadFile, ListFiles, ReadPdf) for tool in tools):
        raise InvalidDropInError("blind review tools must be read_file, list_files or read_pdf implementations")


class ShellArguments(Arguments):
    command: str = Field(description="A bash command line, run from the workspace root.")
    background: bool = Field(
        False,
        description=(
            "Start the command as a detached job and return at once with its PID and log file instead of waiting. "
            "Use it for anything that may outlast the timeout, such as training or a benchmark."
        ),
    )


class ShellOptions(Options):
    timeout_seconds: float = 600


@TOOLS.register
class RunShell(Tool):
    type_name = "run_shell"
    Arguments = ShellArguments
    Options = ShellOptions

    @property
    def description(self) -> str:  # type: ignore[override]
        return (
            "Run a bash command in the workspace root. Returns the exit code and combined output. A command "
            f"still running after {self.options.timeout_seconds:g}s is killed and returns its output so far; "
            f"set background=true to run longer jobs detached, logging to a file under {JOBS_DIR}/."
        )

    async def invoke(self, ctx: RunContext, args: ShellArguments) -> str:
        if args.background:
            return ctx.workspace.run_background(args.command)
        return await ctx.workspace.run_shell_async(args.command, self.options.timeout_seconds)


class CommandOptions(Options):
    command: str
    description: str
    timeout_seconds: float = 600


@TOOLS.register
class Command(Tool):
    """A fixed command exposed as a no-argument tool, so a drop-in can declare checks without code."""

    type_name = "command"
    Options = CommandOptions

    @property
    def description(self) -> str:  # type: ignore[override]
        return self.options.description

    async def invoke(self, ctx: RunContext, args: Arguments) -> str:
        return ctx.workspace.run_shell(self.options.command, self.options.timeout_seconds)


class RestArguments(Arguments):
    seconds: int = Field(description="How long you would like to wait.")
    reason: str = Field(description="What you are waiting for.")


class RestOptions(Options):
    min_seconds: float = Field(10, gt=0)
    max_seconds: float = Field(300, gt=0)
    total_seconds: float = Field(3600, ge=0)


@TOOLS.register
class Rest(Tool):
    """Waiting is a scaffold decision: the drop-in bounds each rest and the total, the agent only asks."""

    type_name = "rest"
    description = (
        "Pause before checking for something external again, such as a reply to a question you asked. "
        "The scaffold bounds each rest and the total time you may rest."
    )
    Arguments = RestArguments
    Options = RestOptions

    def __init__(self, name: str, options: RestOptions) -> None:
        super().__init__(name, options)
        self.used_seconds = 0.0

    async def invoke(self, ctx: RunContext, args: RestArguments) -> str:
        policy = self.options
        remaining = policy.total_seconds - self.used_seconds
        if remaining <= 0:
            return (
                f"Rest budget exhausted ({self.used_seconds:g}s used of {policy.total_seconds:g}s). "
                "Do not wait any longer: continue with what you have and record any assumption you make."
            )
        granted = min(max(args.seconds, policy.min_seconds), policy.max_seconds, remaining)
        waited = await ctx.wait(granted)
        self.used_seconds += waited
        wake = " Woke early for operator steering." if waited < granted else ""
        return (
            f"Rested {waited:g}s ({args.reason}).{wake} "
            f"Rest budget left: {policy.total_seconds - self.used_seconds:g}s."
        )


# Starts every successful restart_context result; the runtime cuts the orchestrator's history only at such a result.
RESTARTED = "Context restarted."


class RestartArguments(Arguments):
    handoff: str = Field(
        min_length=1,
        max_length=20_000,
        description=(
            "Notes for your next self: the direction you are taking and why, what carries over (data, code, findings, "
            "reviewer points that still apply), what not to repeat, and where the archive of the old direction is."
        ),
    )


@TOOLS.register
class RestartContext(Tool):
    """The orchestrator's deliberate context reset: its runtime drops the conversation before this call."""

    type_name = "restart_context"
    description = (
        "Clear your conversation history and continue from a handoff you write. Use it after archiving a "
        "direction you are abandoning, so its conversation stops shaping your decisions. Your "
        "instructions, the workspace (PLAN.md, LOG.md, archives) and your delegates' work are unaffected; "
        "only your earlier conversation leaves your context."
    )
    Arguments = RestartArguments

    async def invoke(self, ctx: RunContext, args: RestartArguments) -> str:
        return (
            f"{RESTARTED} Your earlier conversation has left your context; the run's state keeps it. "
            f"Continue from your handoff:\n\n{args.handoff}"
        )


@TOOLS.register
class BudgetStatus(Tool):
    type_name = "budget_status"
    description = "Refresh the run's token, dollar, time and external resource usage against its budgets."

    async def invoke(self, ctx: RunContext, args: Arguments) -> str:
        return await ctx.budget_status(force=True)


@TOOLS.register
class Escalate(Tool):
    type_name = "escalate"
    description = (
        "Ask the operator to fix a broken resource or take another action. Include the failure, "
        "diagnosis, requested action and independent work you will continue. Reuse request_id "
        "for retries of the same request. Replies arrive through operator steering."
    )
    Arguments = Escalation

    async def invoke(self, ctx: RunContext, args: Escalation) -> str:
        if ctx.steering is None:
            raise ToolError("escalate requires runtime.steering")
        return await ctx.steering.escalate(args)
