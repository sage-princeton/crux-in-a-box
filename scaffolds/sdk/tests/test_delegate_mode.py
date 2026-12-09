"""Every run uses durable background delegates; the retired legacy delegate settings are rejected before any model call."""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from crux_scaffold.coding_agent_adapter import CodingResult
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.workspace import RunContext

from drop_ins import edit
from scripted import ScriptedModel, call, say

COMMUNICATION = ["send_message", "interrupt_delegate", "request_progress", "delegate_inbox"]


@pytest.mark.parametrize("key", ["interactive_delegates", "background_coding"])
@pytest.mark.parametrize("value", ["true", "false"])
def test_retired_delegate_settings_are_rejected(
    drop_in_dir: Path, assemble: Callable[..., Scaffold], key: str, value: str
) -> None:
    """A drop-in that still selects a delegate mode must remove the setting.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    :param key: Retired runtime setting.
    :param value: Either former value.
    """
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write(f"\n[runtime]\n{key} = {value}\n")
    with pytest.raises(InvalidDropInError, match=f"runtime.{key} was removed"):
        assemble(drop_in_dir)


def test_default_run_grants_background_dispatch_and_communication(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Without any runtime setting, the orchestrator dispatches durable tasks and has no legacy result tools.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    """
    scaffold = assemble(drop_in_dir)
    scaffold.runtime.build()
    agents = scaffold.runtime.inventory.agents
    assert [tool.name for tool in agents["pm"].tools][-6:] == ["engineer", "reviewer", *COMMUNICATION]
    assert [tool.name for tool in agents["reviewer"].tools] == ["read_file", "ask_pi", "report_progress"]


def test_nested_delegates_are_rejected(drop_in_dir: Path, assemble: Callable[..., Scaffold]) -> None:
    """Only the orchestrator may delegate.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    """
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = 4\ndelegates = ["engineer"]')
    with pytest.raises(InvalidDropInError, match="direct orchestrator delegates only"):
        assemble(drop_in_dir).runtime.build()


def test_capacity_queues_a_second_delegate_until_the_first_finishes(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """With one slot, a second background task waits for the running one and both results are collected.

    :param drop_in_dir: Temporary configuration.
    :param assemble: Scaffold constructor with scripted models.
    """
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write("\n[delegation]\nmax_concurrent = 1\n")
    reviewer = ScriptedModel(say("reviewed"))
    pm = ScriptedModel(
        [call("engineer", {"brief": "build"}, "p1"), call("reviewer", {"brief": "review"}, "p2")],
        call("delegate_inbox", {"wait_seconds": 5}, "p3"),
        call("delegate_inbox", {"wait_seconds": 5}, "p4"),
        say("done"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})
    started, release = asyncio.Event(), asyncio.Event()
    original = scaffold.coding_agents["engineer"].execute

    async def execute(brief: str, ctx: RunContext) -> CodingResult:
        """Hold the only slot until the reviewer has been observed waiting.

        :param brief: Engineer assignment.
        :param ctx: Coding invocation context.
        :returns: The scripted coding result.
        """
        started.set()
        await release.wait()
        return await original(brief, ctx)

    scaffold.coding_agents["engineer"].execute = execute  # type: ignore[method-assign]

    async def run() -> str:
        """Release the engineer only after confirming the reviewer has not started.

        :returns: Final orchestrator output.
        """
        task = asyncio.create_task(scaffold.run())
        await started.wait()
        await asyncio.sleep(0.05)
        assert reviewer.inputs == []
        release.set()
        return (await task).final_output

    assert asyncio.run(asyncio.wait_for(run(), 5)) == "done"
    assert len(reviewer.inputs) == 1
