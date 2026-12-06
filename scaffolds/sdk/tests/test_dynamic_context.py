import asyncio  # noqa: D100  # TODO(AE-397)
import json
from datetime import UTC, datetime, timedelta

import pytest

from crux_scaffold.context_strategies import STANDING_CONTEXT_HEADER
from crux_scaffold.loop import IterationRecord, StateFile

from drop_ins import edit
from scripted import ScriptedModel, call, say

START = datetime(2026, 11, 4, 6, 29, 2, tzinfo=UTC)


@pytest.mark.parametrize("strategy", ['type = "persistent"', 'type = "trim_recent"\nmax_items = 1'])
@pytest.mark.parametrize("next_task", ["Plan experiment B", "Check experiment A"])
# docstr-coverage:excused `TODO(AE-397): document test_fresh_context_follows_history_without_entering_the_session.`
def test_fresh_context_follows_history_without_entering_the_session(drop_in_dir, assemble, strategy, next_task):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", 'orchestrator = "pm"', f'orchestrator = "pm"\n[context]\n{strategy}')
    edit(
        drop_in_dir,
        "scaffold.toml",
        'context = ["workspace/AGENTS.md"]',
        'context = ["workspace/AGENTS.md"]\nworkspace_context = ["STATE.md"]',
    )
    (drop_in_dir / "workspace/STATE.md").write_text("Experiment A is running.")
    pm = ScriptedModel(
        call("write_file", {"path": "STATE.md", "content": "Experiment A succeeded; see a.csv."}, "w"),
        say("finished"),
        say("next"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            await scaffold.workflow.run("Check experiment A", workflow="main")
            await scaffold.workflow.run(next_task, workflow="main")
            return await scaffold.runtime.session.get_items()

    stored = asyncio.run(run())
    assert "PM standing context." in pm.instructions[0]
    assert len(set(pm.instructions)) == 1
    assert all("Experiment A" not in instructions for instructions in pm.instructions)
    assert "Experiment A is running." in pm.inputs[0][-1]["content"]
    assert pm.inputs[0][-1]["content"].endswith("Check experiment A")
    assert "Experiment A succeeded" in pm.inputs[1][-1]["content"]
    assert pm.inputs[1][-2]["type"] == "function_call_output"
    assert pm.inputs[2][-1]["content"].endswith(next_task)
    assert "# Current task" not in pm.inputs[1][-1]["content"]
    assert sum(item.get("content") == "Check experiment A" for item in pm.inputs[2]) == (
        strategy == 'type = "persistent"'
    )
    assert all(str(items).count("<research_context>") == 1 for items in pm.inputs)
    assert "<research_context>" not in str(stored)
    assert STANDING_CONTEXT_HEADER not in str(stored)
    assert sum(item.get("content") == "Check experiment A" for item in stored) == 1 + (
        next_task == "Check experiment A"
    )


# docstr-coverage:excused `TODO(AE-397): document test_restart_filters_legacy_snapshots_in_both_wire_shapes.`
def test_restart_filters_legacy_snapshots_in_both_wire_shapes(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            await scaffold.runtime.session.add_items(
                [
                    {"role": "developer", "content": STANDING_CONTEXT_HEADER + "STALE_STRING"},
                    {
                        "type": "message",
                        "role": "developer",
                        "id": "msg_old",
                        "content": [{"type": "input_text", "text": STANDING_CONTEXT_HEADER + "STALE_PARTS"}],
                    },
                    {"role": "user", "content": "Historical scientific question"},
                ]
            )
            await scaffold.workflow.run("Continue", workflow="main")

    asyncio.run(run())
    assert "STALE" not in str(pm.inputs)
    assert "Historical scientific question" in str(pm.inputs)


# docstr-coverage:excused `TODO(AE-397): document test_workflow_and_rest_changes_do_not_change_instructions.`
def test_workflow_and_rest_changes_do_not_change_instructions(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold = assemble(drop_in_dir)
    before = scaffold._instructions("pm")
    scaffold.state.iteration = 4
    scaffold.state.history.append(IterationRecord(phase="main", iteration=3, completed=True, gates=[]))
    scaffold.tools["rest"].used_seconds = 30
    assert scaffold._instructions("pm") == before
    state = scaffold._research_context("pm")
    assert "iteration 4" in state and "60s remaining" in state
    assert "iteration 3" in state


# docstr-coverage:excused `TODO(AE-397): document test_every_call_states_the_process_start_and_restarts.`
def test_every_call_states_the_process_start_and_restarts(drop_in_dir, assemble, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm})
    assert "Scaffold process started" not in scaffold._research_context("pm")
    scaffold.context.now = lambda: START
    asyncio.run(scaffold.run())
    assert "Scaffold process started 2026-11-04T06:29:02Z; restarts this run: 0." in pm.inputs[0][-1]["content"]
    saved = StateFile(tmp_path / "state").load()
    assert (saved.process_started_at, saved.restarts) == (START, 0)

    # A state file written before these fields existed, with a recorded run start: the next launch is a restart.
    old = json.loads((tmp_path / "state/state.json").read_text())
    del old["process_started_at"], old["restarts"]
    (tmp_path / "state/state.json").write_text(json.dumps({**old, "phase_index": 0}))
    pm = ScriptedModel(say("done"))
    resumed = assemble(drop_in_dir, {"pm": pm})
    resumed.context.now = lambda: START + timedelta(hours=1)
    asyncio.run(resumed.run())
    assert "Scaffold process started 2026-11-04T07:29:02Z; restarts this run: 1." in pm.inputs[0][-1]["content"]
    saved = StateFile(tmp_path / "state").load()
    assert (saved.usage.started_at, saved.process_started_at, saved.restarts) == (START, START + timedelta(hours=1), 1)


# docstr-coverage:excused `TODO(AE-397): document test_coding_context_is_refreshed_in_the_brief_not_developer_instructions.`
def test_coding_context_is_refreshed_in_the_brief_not_developer_instructions(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'context = ["workspace/ENGINEERING.md"]',
        'context = ["workspace/ENGINEERING.md"]\nworkspace_context = ["STATE.md"]',
    )
    scaffold = assemble(drop_in_dir)
    worker = scaffold.coding_agents["engineer"]
    (drop_in_dir / "workspace/STATE.md").write_text("Current experiment result.")
    asyncio.run(worker.run("Implement follow-up", scaffold.context))
    assert "Current experiment result." in worker.briefs[0]
    assert worker.briefs[0].endswith("Implement follow-up")
    assert "Current experiment result." not in worker.instructions[0]
    assert "Engineering standing context." in worker.instructions[0]


# docstr-coverage:excused `TODO(AE-397): document test_coding_brief_carries_the_resource_status_at_dispatch.`
def test_coding_brief_carries_the_resource_status_at_dispatch(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'context = ["workspace/ENGINEERING.md"]',
        'context = ["workspace/ENGINEERING.md"]\nworkspace_context = ["STATE.md"]',
    )
    scaffold = assemble(drop_in_dir)
    worker = scaffold.coding_agents["engineer"]
    (drop_in_dir / "workspace/STATE.md").write_text("Current experiment result.")
    status = asyncio.run(scaffold.context.budget_status())
    asyncio.run(worker.run("Implement follow-up", scaffold.context))
    brief = worker.briefs[0]
    assert f"<resource_status>\n{status}\n</resource_status>" in brief
    assert brief.index("<research_context>") < brief.index("<resource_status>") < brief.index("# Current task")
    assert brief.endswith("Implement follow-up")
    assert "elapsed time:" not in worker.instructions[0]
