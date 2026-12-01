import asyncio  # noqa: D100  # TODO(AE-397)
import os
import re
import signal
import time
from contextlib import suppress
from pathlib import Path

import pytest

from crux_scaffold.telemetry import NullTelemetry
from crux_scaffold.tools import TOOLS, Arguments
from crux_scaffold.usage import Budget, UsageLedger
from crux_scaffold.workspace import RunContext, Workspace


# docstr-coverage:excused `TODO(AE-397): document context.`
def context(tmp_path: Path, slept: list, budget: Budget | None = None) -> RunContext:
    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        slept.append(seconds)

    (tmp_path / "ws").mkdir(exist_ok=True)
    return RunContext(
        Workspace(tmp_path / "ws"),
        tmp_path / "state",
        {},
        UsageLedger(),
        budget or Budget(),  # type: ignore[call-arg]  # TODO(AE-399)
        NullTelemetry(),
        sleep,
    )


# docstr-coverage:excused `TODO(AE-397): document rest_args.`
def rest_args(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return TOOLS.get("rest").Arguments(seconds=seconds, reason="reply")  # type: ignore[call-arg]  # TODO(AE-399)


# docstr-coverage:excused `TODO(AE-397): document test_rest_is_clamped_to_its_policy_and_accumulates.`
def test_rest_is_clamped_to_its_policy_and_accumulates(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    slept = []  # type: ignore[var-annotated]  # TODO(AE-399)
    ctx = context(tmp_path, slept)
    rest = TOOLS.create("rest", {"min_seconds": 5, "max_seconds": 60, "total_seconds": 90})
    replies = [asyncio.run(rest.invoke(ctx, rest_args(seconds))) for seconds in (1, 600, 60)]
    assert slept == [5, 60, 25]
    assert replies[0].startswith("Rested 5s (reply)")  # type: ignore[union-attr]  # TODO(AE-399)
    assert replies[2].endswith("Rest budget left: 0s.")  # type: ignore[union-attr]  # TODO(AE-399)


# docstr-coverage:excused `TODO(AE-397): document test_exhausted_rest_budget_returns_immediately_and_says_to_proceed.`
def test_exhausted_rest_budget_returns_immediately_and_says_to_proceed(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    slept = []  # type: ignore[var-annotated]  # TODO(AE-399)
    rest = TOOLS.create("rest", {"total_seconds": 0})
    message = asyncio.run(rest.invoke(context(tmp_path, slept), rest_args(30)))
    assert message.startswith("Rest budget exhausted")  # type: ignore[union-attr]  # TODO(AE-399)
    assert "Do not wait any longer" in message
    assert slept == []


# docstr-coverage:excused `TODO(AE-397): document test_budget_status_reports_usage_against_the_limit.`
def test_budget_status_reports_usage_against_the_limit(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    ctx = context(tmp_path, [], Budget(max_total_tokens=1000))  # type: ignore[call-arg]  # TODO(AE-399)
    ctx.usage.add("pm", 300, 100)
    ctx.usage.add("engineer", 50, 50)
    report = asyncio.run(TOOLS.create("budget_status", {}).invoke(ctx, Arguments()))
    assert "total tokens: 500 of 1,000" in report
    assert "tokens remaining: 500" in report
    assert "  engineer: 100 tokens over 1 requests\n  pm: 400 tokens over 1 requests" in report
    assert "model spend: unavailable" in report


# docstr-coverage:excused `TODO(AE-397): document test_command_tool_runs_its_declared_command.`
def test_command_tool_runs_its_declared_command(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    tool = TOOLS.create("site_tests", {"type": "command", "command": "echo checked", "description": "Run checks."})
    assert tool.description == "Run checks."
    assert asyncio.run(tool.invoke(context(tmp_path, []), Arguments())) == "exit_code=0\nchecked\n"


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_runs_the_agents_command_with_the_declared_timeout.`
def test_run_shell_runs_the_agents_command_with_the_declared_timeout(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    tool = TOOLS.create("run_shell", {"timeout_seconds": 1})
    ctx = context(tmp_path, [])
    assert asyncio.run(tool.invoke(ctx, tool.Arguments(command="echo hi"))) == "exit_code=0\nhi\n"  # type: ignore[call-arg]  # TODO(AE-399)
    timed_out = asyncio.run(tool.invoke(ctx, tool.Arguments(command="echo early; sleep 5")))  # type: ignore[call-arg]  # TODO(AE-399)
    assert timed_out == "exit_code=timeout after 1s\nearly\nkilled at the 1s timeout"


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_timeout_keeps_the_bounded_tail_of_its_output.`
def test_run_shell_timeout_keeps_the_bounded_tail_of_its_output(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    tool = TOOLS.create("run_shell", {"timeout_seconds": 0.5})
    command = "head -c 30000 /dev/zero | tr '\\0' x; echo END; sleep 5"
    out = asyncio.run(tool.invoke(context(tmp_path, []), tool.Arguments(command=command)))  # type: ignore[call-arg]  # TODO(AE-399)
    assert out.startswith("exit_code=timeout after 0.5s\n... 10004 earlier characters omitted\nxxx")  # type: ignore[union-attr]  # TODO(AE-399)
    assert out.endswith("xEND\nkilled at the 0.5s timeout")  # type: ignore[union-attr]  # TODO(AE-399)


# docstr-coverage:excused `TODO(AE-397): document test_run_shell_description_states_the_configured_timeout_and_background_option.`
def test_run_shell_description_states_the_configured_timeout_and_background_option():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert "600s" in TOOLS.create("run_shell", {}).description
    description = TOOLS.create("run_shell", {"timeout_seconds": 17}).description
    assert "17s" in description and "600" not in description
    assert "background" in description


# docstr-coverage:excused `TODO(AE-397): document test_background_shell_job_returns_at_once_outlives_the_timeout_and_logs_its_exit_code.`
def test_background_shell_job_returns_at_once_outlives_the_timeout_and_logs_its_exit_code(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    tool = TOOLS.create("run_shell", {"timeout_seconds": 0.2})
    ctx = context(tmp_path, [])
    command = "echo started; sleep 1.5; echo done; exit 3"
    started = time.monotonic()
    reply = asyncio.run(tool.invoke(ctx, tool.Arguments(command=command, background=True)))  # type: ignore[call-arg]  # TODO(AE-399)
    elapsed = time.monotonic() - started
    pid, log = int(re.search(r"pid=(\d+)", reply)[1]), re.search(r"log=(\S+)", reply)[1]  # type: ignore[arg-type, index]  # TODO(AE-399)
    path = ctx.workspace.root / log
    try:
        assert elapsed < 0.5
        assert log.startswith(".jobs/") and log.endswith(".log")
        assert f"kill -0 {pid}" in reply and f"tail -n 50 {log}" in reply
        assert (ctx.workspace.root / ".jobs/.gitignore").read_text() == "*\n"
        time.sleep(0.5)
        os.kill(pid, 0)
        assert path.read_text() == f"$ {command}\nstarted\n"
        deadline = time.monotonic() + 5
        while "exit_code=" not in path.read_text() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert path.read_text() == f"$ {command}\nstarted\ndone\nexit_code=3\n"
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            pytest.fail("the finished job was not reaped, so kill -0 would still report it running")
    finally:
        if "exit_code=" not in path.read_text():
            with suppress(ProcessLookupError):
                os.killpg(pid, signal.SIGKILL)


# docstr-coverage:excused `TODO(AE-397): document test_shell_yields_and_cancellation_reaps_its_process.`
def test_shell_yields_and_cancellation_reaps_its_process(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    tool = TOOLS.create("run_shell", {})
    ctx = context(tmp_path, [])

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        task = asyncio.create_task(tool.invoke(ctx, tool.Arguments(command="echo $$ > pid; exec sleep 5")))  # type: ignore[call-arg]  # TODO(AE-399)
        for _ in range(100):
            if (ctx.workspace.root / "pid").exists():
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "Shell execution blocked the resource monitor"
        pid = int((ctx.workspace.root / "pid").read_text())
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    asyncio.run(exercise())


# docstr-coverage:excused `TODO(AE-397): document test_read_pdf_renders_a_compact_palette_png_that_keeps_text_and_colour.`
def test_read_pdf_renders_a_compact_palette_png_that_keeps_text_and_colour(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    from io import BytesIO

    from PIL import Image
    from test_blind_review import submission_pdf

    ctx = context(tmp_path, [])
    (tmp_path / "ws" / "paper.pdf").write_bytes(submission_pdf())
    tool = TOOLS.create("read_pdf", {})
    text, image = asyncio.run(tool.invoke(ctx, tool.Arguments(path="paper.pdf", page=1)))  # type: ignore[call-arg, str-unpack]  # TODO(AE-399)
    assert text.startswith("Page 1 of 1") and "Result: 42" in text  # type: ignore[operator, union-attr]  # TODO(AE-399)
    with Image.open(BytesIO(image.png)) as rendered:  # type: ignore[union-attr]  # TODO(AE-399)
        # Page images accumulate in a conversation and providers cap request size, so pages are sent as
        # 256-colour palette PNGs: about a quarter of an RGB PNG, with text and figure colours intact.
        assert rendered.format == "PNG" and rendered.mode == "P"
        assert rendered.size == (480, 480)  # a 240 pt page at the capped scale of 2
        red, green, blue = rendered.convert("RGB").getpixel((160, 320))  # type: ignore[misc]  # inside the blue square  # TODO(AE-399)
        assert blue > 200 and red < 60 and green < 60


def test_command_tool_allows_other_async_work_to_finish(tmp_path: Path) -> None:
    """Verify that another coroutine can release a waiting command.

    :param tmp_path: Isolated workspace for the readiness file.
    """
    ctx = context(tmp_path, [])
    tool = TOOLS.create(
        "check",
        {
            "type": "command",
            "description": "Wait for another task.",
            "command": "while [ ! -f ready ]; do sleep 0.01; done; echo checked",
            "timeout_seconds": 2,
        },
    )

    async def make_ready() -> None:
        """Release the subprocess after it has yielded control."""
        await asyncio.sleep(0)
        ctx.workspace.write_file("ready", "ready")

    async def run() -> str:
        """Run the tool and the task it depends on concurrently.

        :returns: Captured command output.
        """
        output, _ = await asyncio.gather(tool.invoke(ctx, Arguments()), make_ready())
        assert isinstance(output, str)
        return output

    assert asyncio.run(run()) == "exit_code=0\nchecked\n"
