import asyncio  # noqa: D100  # TODO(AE-397)
import json

import pytest

from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk.verdict import Verdict

from drop_ins import add_fake_slack, edit
from scripted import ScriptedModel, call, current_task, say, tool_outputs


# docstr-coverage:excused `TODO(AE-397): document test_coding_agent_delegate_gets_only_the_brief_and_its_standing_context.`
def test_coding_agent_delegate_gets_only_the_brief_and_its_standing_context(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(
        call("engineer", {"brief": "TASK: write NOTE.md"}, "p1"),
        call("delegate_inbox", {"wait_seconds": 5}, "p2"),
        say("Engineer finished."),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    outcome = asyncio.run(scaffold.run())
    engineer = scaffold.coding_agents["engineer"]
    assert (outcome.status, outcome.final_output) == ("completed", "Engineer finished.")
    assert list(map(current_task, engineer.briefs)) == ["TASK: write NOTE.md"]
    assert engineer.developer_instructions == (
        "# Standing context: workspace/ENGINEERING.md\n\nEngineering standing context."
    )
    assert (scaffold.drop_in.workspace / "site/NOTE.md").read_text() == "done"
    assert json.loads(tool_outputs(pm.inputs[-1])[-1])["results"][0]["result"] == (
        "[coding agent completed]\nwrote site/NOTE.md"
    )


# docstr-coverage:excused `TODO(AE-397): document test_agent_delegate_sees_its_persona_and_brief_but_not_the_callers_context.`
def test_agent_delegate_sees_its_persona_and_brief_but_not_the_callers_context(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    reviewer = ScriptedModel(say("looks fine"))
    pm = ScriptedModel(
        call("reviewer", {"brief": "Review NOTE.md"}, "p1"),
        call("delegate_inbox", {"wait_seconds": 5}, "p2"),
        say("Reviewed."),
    )
    asyncio.run(assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer}).run())
    assert len(reviewer.instructions) == 1
    assert reviewer.instructions[0].startswith("You are the reviewer.")
    assert "Review NOTE.md" in str(reviewer.inputs[0])
    assert "Handle the request" not in str(reviewer.inputs[0])


# docstr-coverage:excused `TODO(AE-397): document test_each_delegate_invocation_reads_current_workspace_context.`
def test_each_delegate_invocation_reads_current_workspace_context(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'description = "Reviews a change and reports problems."',
        'description = "Reviews a change and reports problems."\nworkspace_context = ["REQUEST.md"]',
    )
    edit(
        drop_in_dir,
        "scaffold.toml",
        'context = ["workspace/ENGINEERING.md"]',
        'context = ["workspace/ENGINEERING.md"]\nworkspace_context = ["REQUEST.md"]',
    )
    reviewer = ScriptedModel(say("first review"), say("second review"))
    pm = ScriptedModel(
        call("reviewer", {"brief": "review"}, "p1"),
        call("delegate_inbox", {"wait_seconds": 5}, "p1c"),
        call("write_file", {"path": "REQUEST.md", "content": "New acceptance criteria."}, "p2"),
        call("reviewer", {"brief": "review again"}, "p3"),
        call("delegate_inbox", {"wait_seconds": 5}, "p3c"),
        call("engineer", {"brief": "implement"}, "p4"),
        call("delegate_inbox", {"wait_seconds": 5}, "p4c"),
        say("done"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})
    asyncio.run(scaffold.run())
    assert "Not created yet" in str(reviewer.inputs[0])
    assert "New acceptance criteria." in str(reviewer.inputs[1])
    assert "first review" not in str(reviewer.inputs[1])
    assert "PM standing context." not in str(reviewer.inputs)
    assert "New acceptance criteria." in scaffold.coding_agents["engineer"].briefs[0]


# docstr-coverage:excused `TODO(AE-397): document test_subagent_out_of_turns_reports_an_error_to_its_caller.`
def test_subagent_out_of_turns_reports_an_error_to_its_caller(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    reviewer = ScriptedModel(*[call("read_file", {"path": "AGENTS.md"}, f"r{i}") for i in range(6)])
    pm = ScriptedModel(
        call("reviewer", {"brief": "loop"}, "p1"),
        call("delegate_inbox", {"wait_seconds": 5}, "p2"),
        say("recovered"),
    )
    outcome = asyncio.run(assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer}).run())
    assert outcome.final_output == "recovered"
    result = json.loads(tool_outputs(pm.inputs[-1])[-1])["results"][0]
    assert (result["status"], result["result"]) == ("failed", "Delegate reached its maximum number of turns.")


# docstr-coverage:excused `TODO(AE-397): document test_tool_errors_are_returned_to_the_model.`
def test_tool_errors_are_returned_to_the_model(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(
        call("read_file", {"path": "../secrets"}, "p1"), call("read_file", {"pth": "x"}, "p2"), say("ok")
    )
    asyncio.run(assemble(drop_in_dir, {"pm": pm}).run())
    assert tool_outputs(pm.inputs[1]) == ["error: ../secrets is outside the workspace"]
    assert "Extra inputs are not permitted" in tool_outputs(pm.inputs[2])[1]


# docstr-coverage:excused `TODO(AE-397): document test_usage_is_recorded_per_agent_and_persisted.`
def test_usage_is_recorded_per_agent_and_persisted(drop_in_dir, assemble, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(call("engineer", {"brief": "x"}, "p1"), say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm})
    asyncio.run(scaffold.run())
    usage = scaffold.context.usage.by_source
    assert (usage["pm"].requests, usage["pm"].total_tokens) == (2, 30)
    assert usage["engineer"].total_tokens == 150
    assert json.loads((tmp_path / "state/state.json").read_text())["usage"]["by_source"]["pm"]["requests"] == 2


# docstr-coverage:excused `TODO(AE-397): document test_unknown_tool_type_is_a_config_error.`
def test_unknown_tool_type_is_a_config_error(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", 'tools = ["read_file", "write_file", "rest"]', 'tools = ["deploy"]')
    with pytest.raises(InvalidDropInError, match="unknown tool type 'deploy'"):
        assemble(drop_in_dir)


# docstr-coverage:excused `TODO(AE-397): document test_agent_can_run_a_shell_command_and_read_its_result.`
def test_agent_can_run_a_shell_command_and_read_its_result(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", 'tools = ["read_file", "write_file", "rest"]', 'tools = ["run_shell"]')
    pm = ScriptedModel(
        call("run_shell", {"command": "printf shell-ok > RESULT.txt; cat RESULT.txt"}, "p1"), say("done")
    )
    outcome = asyncio.run(assemble(drop_in_dir, {"pm": pm}).run())
    assert outcome.status == "completed"
    assert (drop_in_dir / "workspace/RESULT.txt").read_text() == "shell-ok"
    assert tool_outputs(pm.inputs[-1]) == ["exit_code=0\nshell-ok"]


# docstr-coverage:excused `TODO(AE-397): document test_every_agent_takes_the_run_model_and_effort_from_the_env.`
def test_every_agent_takes_the_run_model_and_effort_from_the_env(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold = assemble(drop_in_dir, env={"CRUX_MODEL": "gpt-test", "CRUX_REASONING_EFFORT": "low"})
    scaffold.runtime.build()
    assert {
        name: (agent.model, agent.model_settings.reasoning.effort)
        for name, agent in scaffold.runtime.inventory.agents.items()
    } == {"pm": ("gpt-test", "low"), "reviewer": ("gpt-test", "low")}


# docstr-coverage:excused `TODO(AE-397): document test_a_run_without_crux_model_is_a_config_error.`
def test_a_run_without_crux_model_is_a_config_error(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(InvalidDropInError, match="CRUX_MODEL is not set"):
        assemble(drop_in_dir, env={}).runtime.build()


@pytest.mark.parametrize(
    "anchor,setting",
    [
        ("max_turns = 4", 'model = "gpt-other"'),
        ("max_turns = 4", 'reasoning_effort = "high"'),
        ('type = "scripted"', 'model = "gpt-other"'),
        ('type = "scripted"', 'reasoning_effort = "high"'),
        ('orchestrator = "pm"', '[runtime]\nmodel = "gpt-other"'),
        ('orchestrator = "pm"', '[runtime]\nreasoning_effort = "high"'),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_a_drop_in_cannot_set_a_model_or_effort.`
def test_a_drop_in_cannot_set_a_model_or_effort(drop_in_dir, assemble, anchor, setting):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    if anchor.startswith("orchestrator"):
        (drop_in_dir / "scaffold.toml").write_text((drop_in_dir / "scaffold.toml").read_text() + "\n" + setting + "\n")
    else:
        edit(drop_in_dir, "scaffold.toml", anchor, f"{anchor}\n{setting}")
    with pytest.raises(InvalidDropInError, match="Extra inputs are not permitted"):
        assemble(drop_in_dir)


# docstr-coverage:excused `TODO(AE-397): document test_mcp_server_gets_its_declared_env_but_not_the_scaffold_secrets.`
def test_mcp_server_gets_its_declared_env_but_not_the_scaffold_secrets(drop_in_dir, assemble, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    add_fake_slack(drop_in_dir)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-scaffold-only")
    log = tmp_path / "slack.jsonl"
    pm = ScriptedModel(
        call("conversations_history", {"channel_id": "C123"}, "p1"),
        call("conversations_add_message", {"channel_id": "C123", "payload": "Which pages?"}, "p2"),
        say("asked"),
    )
    asyncio.run(
        assemble(
            drop_in_dir,
            {"pm": pm},
            env={"CRUX_MODEL": "unscripted", "FAKE_SLACK_LOG": str(log), "SLACK_BOT_TOKEN": "xoxb-test"},
        ).run()
    )
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert [entry["tool"] for entry in entries] == ["conversations_history", "conversations_add_message"]
    assert entries[0]["saw_openai_key"] is False
    assert entries[1]["payload"] == "Which pages?"


# docstr-coverage:excused `TODO(AE-397): document test_the_judge_is_an_isolated_agent_that_checks_the_work_with_its_tools.`
def test_the_judge_is_an_isolated_agent_that_checks_the_work_with_its_tools(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    verdict = Verdict(passed=False, feedback="AGENTS.md says nothing about tests", next_prompt="Add tests.")
    judge = ScriptedModel(call("read_file", {"path": "AGENTS.md"}, "j1"), say(verdict.model_dump_json()))
    pm = ScriptedModel()
    scaffold = assemble(drop_in_dir, {"judge": judge, "pm": pm})
    scaffold.runtime.build()
    result = asyncio.run(
        scaffold.reviewer.judge("request_met", "Pass if tested.", "The evidence.", tools=["read_file"], max_turns=4)
    )
    assert result == verdict
    assert judge.instructions == ["Pass if tested.", "Pass if tested."]
    assert "The evidence." in str(judge.inputs[0])
    assert tool_outputs(judge.inputs[1]) == ["PM standing context.\n"]
    assert scaffold.context.usage.by_source["judge:request_met"].requests == 2
    assert pm.inputs == []


# docstr-coverage:excused `TODO(AE-397): document test_a_judge_that_runs_out_of_turns_fails_with_the_reason.`
def test_a_judge_that_runs_out_of_turns_fails_with_the_reason(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    judge = ScriptedModel(*[call("read_file", {"path": "AGENTS.md"}, f"j{i}") for i in range(3)])
    scaffold = assemble(drop_in_dir, {"judge": judge})
    scaffold.runtime.build()
    result = asyncio.run(scaffold.reviewer.judge("request_met", "rubric", "evidence", tools=["read_file"], max_turns=2))
    assert (result.passed, result.next_prompt) == (False, None)
    assert "judge ran out of turns (2)" in result.feedback


# docstr-coverage:excused `TODO(AE-397): document test_the_scaffold_builds_the_tools_a_judge_names.`
def test_the_scaffold_builds_the_tools_a_judge_names(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    (drop_in_dir / "rubric.md").write_text("Judge it.")
    with (drop_in_dir / "scaffold.toml").open("a") as toml:
        toml.write('\n[gates.review]\ntype = "llm_judge"\nrubric = "rubric.md"\ntools = ["list_files"]\n')
    assert "list_files" in assemble(drop_in_dir).tools
