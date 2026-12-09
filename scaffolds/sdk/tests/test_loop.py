import asyncio  # noqa: D100  # TODO(AE-397)
import json

import pytest

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.gates import GATES
from crux_scaffold.loop import LOOPS, RunState, StateFile
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.telemetry import NullTelemetry
from crux_scaffold.usage import Budget
from crux_scaffold.workspace import RunContext, Workspace

from fakes import FakeRuntime, done

TWO_PHASES = {
    "type": "phased",
    "phases": [
        {
            "name": "clarify",
            "prompt": "PROMPT.md",
            "continue_prompt": "prompts/continue.md",
            "gates": ["spec"],
            "max_iterations": 2,
        },
        {
            "name": "build",
            "prompt": "prompts/build.md",
            "gates": ["review"],
            "max_iterations": 3,
            "continue_prompt": "prompts/continue.md",
            "interval_seconds": 7,
        },
    ],
}
PASS = [{"passed": True}]


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document loop_env.`
def loop_env(drop_in_dir, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    (drop_in_dir / "prompts/build.md").write_text("Build it.")
    (drop_in_dir / "prompts/continue.md").write_text("Iteration $iteration of $phase failed:\n$feedback")
    drop_in = DropInDirectory.load(drop_in_dir)
    slept = []

    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        slept.append(seconds)

    # docstr-coverage:excused `TODO(AE-397): document make.`
    def make(review=PASS, budget=None, state_dir=tmp_path / "state"):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        store = StateFile(state_dir)
        state = store.load()
        ctx = RunContext(
            Workspace(drop_in.workspace),
            state_dir,
            {},
            state.usage,
            budget or Budget(),  # type: ignore[call-arg]  # TODO(AE-399)
            NullTelemetry(),
            sleep,
        )
        gates = {
            "spec": GATES.create("spec", {"type": "command", "command": "test -s REQUEST.md"}),
            "review": GATES.create("review", {"type": "scripted", "results": review}),
        }
        return LOOPS.create("loop", TWO_PHASES, gates=gates), ctx, state, store

    return drop_in, make, slept


# docstr-coverage:excused `TODO(AE-397): document test_phases_advance_when_their_gates_pass.`
def test_phases_advance_when_their_gates_pass(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, _ = loop_env
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    loop, ctx, state, store = make()
    runtime = FakeRuntime([done("spec written"), done("built")])
    outcome = asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store))
    assert (outcome.status, outcome.phase, outcome.final_output) == ("completed", "build", "built")
    assert runtime.prompts == ["Handle the request in channel C123.", "Build it."]


# docstr-coverage:excused `TODO(AE-397): document test_failed_gates_feed_back_through_the_continue_prompt_until_iterations_run_out.`
def test_failed_gates_feed_back_through_the_continue_prompt_until_iterations_run_out(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, slept = loop_env
    loop, ctx, state, store = make()
    runtime = FakeRuntime([done("no spec"), done("still none")])
    outcome = asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store))
    assert (outcome.status, outcome.phase) == ("iterations_exhausted", "clarify")
    assert runtime.prompts[1].startswith("Iteration 1 of clarify failed:")
    assert "## Gate `spec` failed\n\n$ test -s REQUEST.md\nexit_code=1" in runtime.prompts[1]
    assert slept == []


# docstr-coverage:excused `TODO(AE-397): document test_a_gates_next_prompt_replaces_the_continue_prompt_and_the_phase_interval_applies.`
def test_a_gates_next_prompt_replaces_the_continue_prompt_and_the_phase_interval_applies(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, slept = loop_env
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    review = [
        {"passed": False, "feedback": "no tests", "next_prompt": "Add tests."},
        {"passed": False, "feedback": "still no tests"},
        {"passed": True},
    ]
    loop, ctx, state, store = make(review)
    runtime = FakeRuntime([done(), done("v1"), done("v2"), done("v3")])
    assert asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store)).status == "completed"
    assert runtime.prompts[2] == "Add tests."
    assert runtime.prompts[3] == "Iteration 2 of build failed:\n## Gate `review` failed\n\nstill no tests"
    assert slept == [7, 7]


# docstr-coverage:excused `TODO(AE-397): document test_gates_see_the_phase_iteration_and_final_output.`
def test_gates_see_the_phase_iteration_and_final_output(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, _ = loop_env
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    loop, ctx, state, store = make()
    asyncio.run(loop.run(FakeRuntime([done(), done("built it")]).workflow, drop_in, ctx, state, store))
    seen = loop.gates["review"].seen[0]
    assert (seen.phase, seen.iteration, seen.last_output) == ("build", 1, "built it")


# docstr-coverage:excused `TODO(AE-397): document test_a_turn_that_runs_out_of_turns_fails_the_iteration.`
def test_a_turn_that_runs_out_of_turns_fails_the_iteration(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, _ = loop_env
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    loop, ctx, state, store = make()
    runtime = FakeRuntime([AgentOutcome(final_output="", completed=False), done(), done()])
    asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store))
    assert "Gate `turn` failed\n\nYour previous turn ran out of turns" in runtime.prompts[1]


# docstr-coverage:excused `TODO(AE-397): document test_state_is_saved_after_every_iteration_and_a_restart_resumes.`
def test_state_is_saved_after_every_iteration_and_a_restart_resumes(loop_env, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, _ = loop_env
    loop, ctx, state, store = make()
    asyncio.run(loop.run(FakeRuntime([done("a"), done("b")]).workflow, drop_in, ctx, state, store))
    saved = json.loads((tmp_path / "state/state.json").read_text())
    assert (saved["phase_index"], saved["iteration"], len(saved["history"])) == (0, 2, 2)
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    StateFile(tmp_path / "state").save(RunState(phase_index=1))
    loop, ctx, state, store = make()
    runtime = FakeRuntime([done("built")])
    assert asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store)).status == "completed"
    assert runtime.prompts == ["Build it."]


# docstr-coverage:excused `TODO(AE-397): document test_the_budget_is_a_hard_stop_between_iterations.`
def test_the_budget_is_a_hard_stop_between_iterations(loop_env):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, make, _ = loop_env
    loop, ctx, state, store = make(budget=Budget(max_total_tokens=100))  # type: ignore[call-arg]  # TODO(AE-399)
    ctx.usage.add("pm", 90, 20)
    runtime = FakeRuntime([])
    outcome = asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store))
    assert (outcome.status, runtime.prompts) == ("budget_exhausted", [])


# docstr-coverage:excused `TODO(AE-397): document test_undefined_gates_and_duplicate_phases_are_config_errors.`
def test_undefined_gates_and_duplicate_phases_are_config_errors():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(InvalidDropInError, match="phase 'a' uses undefined gate\\(s\\): tests"):
        LOOPS.create(
            "loop",
            {
                "type": "phased",
                "phases": [{"name": "a", "prompt": "P.md", "continue_prompt": "C.md", "gates": ["tests"]}],
            },
            gates={},
        )
    with pytest.raises(InvalidDropInError, match="unique names"):
        LOOPS.create(
            "loop",
            {
                "type": "phased",
                "phases": [
                    {"name": "a", "prompt": "P.md", "continue_prompt": "C.md"},
                    {"name": "a", "prompt": "P.md", "continue_prompt": "C.md"},
                ],
            },
            gates={},
        )
    with pytest.raises(InvalidDropInError, match="unique names"):
        LOOPS.create(
            "loop",
            {
                "type": "phased",
                "phases": [
                    {"name": "a", "prompt": "P.md", "continue_prompt": "C.md"},
                    {"name": "a", "prompt": "P.md", "continue_prompt": "C.md"},
                ],
            },
            gates={},
        )


# docstr-coverage:excused `TODO(AE-397): document test_every_phase_names_its_continue_prompt.`
def test_every_phase_names_its_continue_prompt():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(InvalidDropInError, match="phases.0.continue_prompt: Field required"):
        LOOPS.create("loop", {"type": "phased", "phases": [{"name": "a", "prompt": "P.md"}]}, gates={})


# docstr-coverage:excused `TODO(AE-397): document test_a_state_file_from_before_restart_tracking_loads.`
def test_a_state_file_from_before_restart_tracking_loads(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    (tmp_path / "state.json").write_text(
        json.dumps(
            {
                "phase_index": 1,
                "iteration": 2,
                "next_prompt": None,
                "history": [],
                "usage": {"started_at": "2026-11-04T06:29:05Z"},
            }
        )
    )
    state = StateFile(tmp_path).load()
    assert (state.phase_index, state.process_started_at, state.restarts) == (1, None, 0)
    assert state.usage.started_at is not None


# docstr-coverage:excused `TODO(AE-397): document test_the_state_file_creates_its_directory_when_it_first_saves.`
def test_the_state_file_creates_its_directory_when_it_first_saves(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    StateFile(tmp_path / "new/state").save(RunState(phase_index=1))
    assert StateFile(tmp_path / "new/state").load().phase_index == 1
    assert (tmp_path / "new/state/state.json").is_file()


# docstr-coverage:excused `TODO(AE-397): document test_an_llm_judge_writes_the_next_prompt.`
def test_an_llm_judge_writes_the_next_prompt(loop_env, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in, _, _ = loop_env
    (drop_in.root / "rubric.md").write_text("Judge it.")
    (drop_in.workspace / "REQUEST.md").write_text("spec")
    store = StateFile(tmp_path / "judged")
    state = store.load()
    slept = []

    # docstr-coverage:excused `TODO(AE-397): document sleep.`
    async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        slept.append(seconds)

    ctx = RunContext(
        Workspace(drop_in.workspace),
        tmp_path / "judged",
        {},
        state.usage,
        Budget(),  # type: ignore[call-arg]  # TODO(AE-399)
        NullTelemetry(),
        sleep,
    )
    gates = {
        "spec": GATES.create("spec", {"type": "command", "command": "test -s REQUEST.md"}),
        "review": GATES.create("review", {"type": "llm_judge", "rubric": "rubric.md"}),
    }
    loop = LOOPS.create("loop", TWO_PHASES, gates=gates)
    runtime = FakeRuntime(
        [done(), done("v1"), done("v2")],
        [
            Verdict(passed=False, feedback="no tests", next_prompt="Add tests."),
            Verdict(passed=True, feedback="ok", next_prompt=None),
        ],
    )
    assert asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store)).status == "completed"
    assert runtime.prompts[2] == "Add tests."
    assert runtime.judged[0][0] == "Judge it."
    assert slept == [7]


def test_phase_withholds_gate_for_finished_uncollected_task(loop_env: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """Carry a finished assignment into the next prompt before checking any gate.

    :param loop_env: Configured loop, workspace and state factory.
    :param monkeypatch: Supply the coordinator's changing outstanding-work view.
    """
    drop_in, make, _ = loop_env
    loop, ctx, state, store = make()
    (drop_in.workspace / "REQUEST.md").write_text("ready")
    runtime = FakeRuntime([done(), done(), done()])
    outstanding = iter([[{"id": "assignment", "status": "completed", "collected": False}], [], []])
    monkeypatch.setattr(runtime, "outstanding", lambda: next(outstanding), raising=False)
    result = asyncio.run(loop.run(runtime.workflow, drop_in, ctx, state, store))
    assert result.status == "completed"
    assert [entry.gate for entry in state.history[0].gates] == ["turn"]
    assert "assignment" in runtime.prompts[1]
    assert [entry.gate for entry in state.history[1].gates] == ["spec"]
