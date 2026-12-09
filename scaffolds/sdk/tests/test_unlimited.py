import asyncio  # noqa: D100  # TODO(AE-397)
import json

import pytest

from crux_scaffold.config import AgentConfig, PhaseConfig
from crux_scaffold.gates import JudgeOptions
from crux_scaffold.openai_agents_sdk.runtime_config import RuntimeConfig
from crux_scaffold.openai_agents_sdk.verdict import Verdict

from drop_ins import edit
from scripted import ScriptedModel, call, say, tool_outputs


@pytest.mark.parametrize(
    "options,required,field",
    [
        (RuntimeConfig, {}, "max_turns"),
        (AgentConfig, {"persona": "pi.md"}, "max_turns"),
        (JudgeOptions, {"rubric": "review.md"}, "max_turns"),
        (PhaseConfig, {"name": "work", "prompt": "p.md", "continue_prompt": "c.md"}, "max_iterations"),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_unlimited_is_explicit_and_invalid_counts_still_fail.`
def test_unlimited_is_explicit_and_invalid_counts_still_fail(options, required, field):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert getattr(options(**required, **{field: "unlimited"}), field) == "unlimited"
    for invalid in (0, -1, True, 1.5, "forever"):
        with pytest.raises(ValueError):
            options(**required, **{field: invalid})


# docstr-coverage:excused `TODO(AE-397): document test_unlimited_orchestrator_and_phases_run_past_defaults.`
def test_unlimited_orchestrator_and_phases_run_past_defaults(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'continue_prompt = "prompts/continue.md"',
        'continue_prompt = "prompts/continue.md"\nmax_iterations = "unlimited"\ngates = ["ready"]',
    )
    with (drop_in_dir / "scaffold.toml").open("a") as stream:
        stream.write("""
[runtime]
max_turns = "unlimited"
[gates.ready]
type = "command"
command = "test -f ready"
[tools.list_files]
""")
    turns = [call("read_file", {"path": "AGENTS.md"}, f"l{i}") for i in range(55)]
    model = ScriptedModel(
        say("Continue"), *turns, call("write_file", {"path": "ready", "content": "yes"}, "done"), say("Finished")
    )
    scaffold = assemble(drop_in_dir, {"pm": model})
    assert asyncio.run(scaffold.run()).status == "completed"
    assert len(scaffold.state.history) == 2
    assert scaffold.context.usage.by_source["pm"].requests == 58


# docstr-coverage:excused `TODO(AE-397): document test_unlimited_judge_uses_sdk_no_limit.`
def test_unlimited_judge_uses_sdk_no_limit(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (drop_in_dir / "scaffold.toml").open("a") as stream:
        stream.write("\n[tools.list_files]\n")
    model = ScriptedModel(
        *[call("list_files", {"path": "."}, f"l{i}") for i in range(25)],
        say(Verdict(passed=True, feedback="Checked", next_prompt=None).model_dump_json()),
    )
    scaffold = assemble(drop_in_dir, {"judge": model})
    verdict = asyncio.run(scaffold.reviewer.judge("review", "Check", "Evidence", tools=["list_files"], max_turns=None))
    assert verdict.passed
    assert scaffold.context.usage.by_source["judge:review"].requests == 26


# docstr-coverage:excused `TODO(AE-397): document test_unlimited_delegate_runs_past_the_sdk_tool_default.`
def test_unlimited_delegate_runs_past_the_sdk_tool_default(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = "unlimited"')
    reviewer = ScriptedModel(*[call("read_file", {"path": "AGENTS.md"}, f"r{i}") for i in range(15)], say("reviewed"))
    pm = ScriptedModel(
        call("reviewer", {"brief": "review"}, "p1"), call("delegate_inbox", {"wait_seconds": 5}, "p2"), say("done")
    )
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})
    assert asyncio.run(scaffold.run()).final_output == "done"
    assert json.loads(tool_outputs(pm.inputs[-1])[-1])["results"][0]["result"] == "reviewed"
    assert scaffold.context.usage.by_source["reviewer"].requests == 16
