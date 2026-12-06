import asyncio  # noqa: D100  # TODO(AE-397)
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_coding_agents import ANSWER, COMMAND, FakeCodex, RecordingTelemetry, completed, item, usage

from crux_scaffold.coding_agent_adapter import CodingResult
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.workspace import RunContext

from drop_ins import edit
from scripted import ScriptedModel, call, current_task, say, tool_outputs


# docstr-coverage:excused `TODO(AE-397): document background.`
def background(root, *, max_turns=50):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (root / "scaffold.toml").open("a") as config:
        config.write(f"\n[runtime]\nbackground_coding = true\nmax_turns = {max_turns}\n")


# docstr-coverage:excused `TODO(AE-397): document test_default_parallel_rest_does_not_release_pi_before_coding_finishes.`
def test_default_parallel_rest_does_not_release_pi_before_coding_finishes(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    pm = ScriptedModel(
        [
            call("engineer", {"brief": "delayed"}, "coding"),
            call("rest", {"seconds": 5, "reason": "coding"}, "rest"),
        ],
        say("done"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    events = []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        started, rested = asyncio.Event(), asyncio.Event()
        execute = scaffold.coding_agents["engineer"].execute

        # docstr-coverage:excused `TODO(AE-397): document delayed.`
        async def delayed(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            started.set()
            await rested.wait()
            assert len(pm.inputs) == 1
            events.append("coding-end")
            return await execute(brief, ctx)

        # docstr-coverage:excused `TODO(AE-397): document sleep.`
        async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            await started.wait()
            events.append("rest-end")
            rested.set()

        scaffold.coding_agents["engineer"].execute = delayed
        scaffold.context.sleep = sleep
        await asyncio.wait_for(scaffold.run(), 3)

    asyncio.run(run())
    assert events == ["rest-end", "coding-end"]
    assert len(pm.inputs) == 2
    assert "[coding agent completed]" in tool_outputs(pm.inputs[-1])[0]
    assert "engineer_result" not in scaffold.runtime.describe()[0]


# docstr-coverage:excused `TODO(AE-397): document test_pi_revises_rest_while_workers_progress_and_collects_results.`
def test_pi_revises_rest_while_workers_progress_and_collects_results(drop_in_dir, assemble, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    edit(
        drop_in_dir,
        "scaffold.toml",
        "min_seconds = 5\nmax_seconds = 60\ntotal_seconds = 90",
        "min_seconds = 10\nmax_seconds = 900\ntotal_seconds = 1645",
    )
    requests = [1, 600, 9000, 100, 1, 1]
    turns = [
        call("engineer", {"brief": "short"}, "short"),
        call("rest", {"seconds": 30, "reason": "small change"}, "short-rest"),
        call("engineer_result", {"wait": True}, "short-result"),
        call("engineer", {"brief": "long"}, "long"),
    ]
    for i, seconds in enumerate(requests):
        turns.extend(
            [
                call("rest", {"seconds": seconds, "reason": f"revised estimate {i}"}, f"rest-{i}"),
                call("engineer_result", {"wait": False}, f"status-{i}"),
            ]
        )
    turns.extend([call("engineer_result", {"wait": True}, "long-result"), say("reviewed both results")])  # type: ignore[list-item]  # TODO(AE-399)
    pm = ScriptedModel(*turns)
    scaffold = assemble(drop_in_dir, {"pm": pm})
    worker = scaffold.coding_agents["engineer"]
    execute, respond = worker.execute, pm.get_response
    granted, progress, finished = [], [], []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        releases = {brief: asyncio.Event() for brief in ("short", "long")}
        active = None

        # docstr-coverage:excused `TODO(AE-397): document delayed.`
        async def delayed(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            nonlocal active
            active = current_task(brief)
            while not releases[current_task(brief)].is_set():
                progress.append(current_task(brief))
                await asyncio.sleep(0)
            result = await execute(brief, ctx)
            finished.append(current_task(brief))
            active = None
            return result

        # docstr-coverage:excused `TODO(AE-397): document sleep.`
        async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            calls, steps = len(pm.inputs), len(progress)
            assert active is not None
            granted.append(seconds)
            for _ in range(3):
                await asyncio.sleep(0)
            assert len(progress) > steps
            assert len(pm.inputs) == calls
            if active == "short":
                releases["short"].set()

        # docstr-coverage:excused `TODO(AE-397): document response.`
        async def response(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            result = await respond(*args, **kwargs)
            if result.output[0].type == "function_call" and result.output[0].call_id == "long-result":
                assert active == "long"
                asyncio.get_running_loop().call_soon(releases["long"].set)
            return result

        worker.execute = delayed
        scaffold.context.sleep = sleep
        pm.get_response = response  # type: ignore[method-assign]  # TODO(AE-399)
        return await asyncio.wait_for(scaffold.run(), 3)

    outcome = asyncio.run(run())
    assert granted == [30, 10, 600, 900, 100, 5]
    assert finished == ["short", "long"]
    assert outcome.final_output == "reviewed both results"
    outputs = tool_outputs(pm.inputs[-1])
    assert sum("[coding agent completed]" in output for output in outputs) == 2
    assert any("Rest budget exhausted" in output for output in outputs)
    assert sum("running" in output.lower() for output in outputs) >= 6
    assert len(pm.inputs) == len(turns)
    saved = json.loads((tmp_path / "state/state.json").read_text())
    assert saved["usage"]["by_source"]["engineer"]["requests"] == 2
    assert list(map(current_task, worker.briefs)) == ["short", "long"]


# docstr-coverage:excused `TODO(AE-397): document test_uncollected_coding_work_cannot_be_replaced.`
def test_uncollected_coding_work_cannot_be_replaced(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(
        call("engineer", {"brief": "first"}, "first"),
        call("engineer", {"brief": "replacement"}, "replace"),
        call("engineer_result", {"wait": True}, "result"),
        say("done"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    asyncio.run(scaffold.run())
    assert list(map(current_task, scaffold.coding_agents["engineer"].briefs)) == ["first"]
    assert "error" in tool_outputs(pm.inputs[-1])[1].lower()


# docstr-coverage:excused `TODO(AE-397): document test_result_errors_are_recoverable_and_worker_exceptions_are_delivered.`
def test_result_errors_are_recoverable_and_worker_exceptions_are_delivered(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(
        call("engineer_result", {"wait": False}, "empty"),
        call("engineer", {"brief": "fail"}, "start"),
        call("engineer_result", {"wait": True}, "result"),
        call("engineer", {"brief": "retry"}, "retry"),
        call("engineer_result", {"wait": True}, "retry-result"),
        say("recovered"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    execute = scaffold.coding_agents["engineer"].execute

    # docstr-coverage:excused `TODO(AE-397): document fail_once.`
    async def fail_once(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        if current_task(brief) == "fail":
            raise RuntimeError("worker failed")
        return await execute(brief, ctx)

    scaffold.coding_agents["engineer"].execute = fail_once
    asyncio.run(scaffold.run())
    outputs = tool_outputs(pm.inputs[-1])
    assert "error" in outputs[0].lower()
    assert "worker failed" in outputs[2]
    assert "[coding agent completed]" in outputs[4]


@pytest.mark.parametrize("max_turns", [1, 50])
# docstr-coverage:excused `TODO(AE-397): document test_uncollected_results_are_drained_before_usage_is_saved.`
def test_uncollected_results_are_drained_before_usage_is_saved(drop_in_dir, assemble, tmp_path, max_turns):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir, max_turns=max_turns)
    pm = ScriptedModel(call("engineer", {"brief": "work"}, "start"), say("finishing"))
    scaffold = assemble(drop_in_dir, {"pm": pm})
    execute = scaffold.coding_agents["engineer"].execute

    # docstr-coverage:excused `TODO(AE-397): document delayed.`
    async def delayed(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        await asyncio.sleep(0.01)
        return await execute(brief, ctx)

    scaffold.coding_agents["engineer"].execute = delayed
    outcome = asyncio.run(scaffold.run())
    assert "[coding agent completed]" in outcome.final_output
    saved = json.loads((tmp_path / "state/state.json").read_text())
    assert saved["usage"]["by_source"]["engineer"]["requests"] == 1
    assert (scaffold.drop_in.workspace / "site/NOTE.md").read_text() == "done"


@pytest.mark.parametrize("cancel", [False, True])
# docstr-coverage:excused `TODO(AE-397): document test_error_or_cancel_stops_worker_before_runtime_exits.`
def test_error_or_cancel_stops_worker_before_runtime_exits(drop_in_dir, assemble, cancel):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(call("engineer", {"brief": "work"}, "start"))
    scaffold = assemble(drop_in_dir, {"pm": pm})
    events = []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        started, stopped = asyncio.Event(), asyncio.Event()
        respond = pm.get_response

        # docstr-coverage:excused `TODO(AE-397): document worker.`
        async def worker(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                events.append("worker-stopped")
                stopped.set()

        # docstr-coverage:excused `TODO(AE-397): document response.`
        async def response(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            if pm.inputs:
                await started.wait()
                if cancel:
                    asyncio.current_task().cancel()  # type: ignore[union-attr]  # TODO(AE-399)
                    await asyncio.sleep(0)
                raise RuntimeError("model failed")
            return await respond(*args, **kwargs)

        scaffold.coding_agents["engineer"].execute = worker
        pm.get_response = response  # type: ignore[method-assign]  # TODO(AE-399)
        with pytest.raises(asyncio.CancelledError if cancel else RuntimeError):
            await asyncio.wait_for(scaffold.run(), 3)
        assert stopped.is_set()
        events.append("runtime-exited")

    asyncio.run(run())
    assert events == ["worker-stopped", "runtime-exited"]


START = datetime(2026, 11, 4, 10, tzinfo=UTC)


# docstr-coverage:excused `TODO(AE-397): document test_a_bounded_result_wait_reports_the_running_brief_and_leaves_it_running.`
def test_a_bounded_result_wait_reports_the_running_brief_and_leaves_it_running(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    edit(
        drop_in_dir,
        "scaffold.toml",
        "background_coding = true",
        "background_coding = true\ncoding_result_wait_seconds = 0.2",
    )
    pm = ScriptedModel(
        call("engineer", {"brief": "long"}, "start"),
        call("engineer_result", {"wait": True}, "bounded"),
        call("engineer_result", {"wait": True}, "collect"),
        say("done"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    worker, respond, clock = scaffold.coding_agents["engineer"], pm.get_response, [START]
    execute = worker.execute
    scaffold.context.now = lambda: clock[0]

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        release = asyncio.Event()

        # docstr-coverage:excused `TODO(AE-397): document delayed.`
        async def delayed(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            await release.wait()
            return await execute(brief, ctx)

        # docstr-coverage:excused `TODO(AE-397): document response.`
        async def response(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            clock[0] += timedelta(seconds=60)
            result = await respond(*args, **kwargs)
            if result.output[0].type == "function_call" and result.output[0].call_id == "collect":
                release.set()
            return result

        worker.execute, pm.get_response = delayed, response  # type: ignore[method-assign]  # TODO(AE-399)
        return await asyncio.wait_for(scaffold.run(), 3)

    assert asyncio.run(run()).final_output == "done"
    running = "running since 2026-11-04T10:01:00+00:00 (60s; last activity 60s ago)"
    outputs = tool_outputs(pm.inputs[-1])
    assert outputs[1] == (
        f"[coding agent running] engineer: {running}. Waited 0.2s; the brief continues. "
        "Use rest before checking again, or call engineer_result(wait=true)."
    )
    assert outputs[2] == "[coding agent completed]\nwrote site/NOTE.md"
    assert len(worker.briefs) == 1
    assert f"Coding briefs: `engineer` {running}." in str(pm.inputs[2])
    assert "Coding briefs" not in str(pm.inputs[0]) + str(pm.inputs[-1])


# docstr-coverage:excused `TODO(AE-397): document test_a_cancelled_brief_stops_once_and_is_reported_to_its_result_tool.`
def test_a_cancelled_brief_stops_once_and_is_reported_to_its_result_tool(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(
        call("engineer", {"brief": "work"}, "start"),
        call("engineer_result", {"wait": True}, "wait"),
        call("engineer_result", {"wait": False}, "check"),
        say("finalized"),
    )
    scaffold = assemble(drop_in_dir, {"pm": pm})
    scaffold.context.now = lambda: START
    runtime, events = scaffold.runtime, []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        waiting, wait = asyncio.Event(), runtime._coding_tasks._delegation.suspend_current

        @asynccontextmanager
        # docstr-coverage:excused `TODO(AE-397): document delegation_wait.`
        async def delegation_wait():  # type: ignore[no-untyped-def]  # TODO(AE-398)
            waiting.set()
            async with wait():
                yield

        # docstr-coverage:excused `TODO(AE-397): document worker.`
        async def worker(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await asyncio.sleep(0.01)  # Stands in for the client close that a second cancellation would abandon.
                events.append("stopped")
                raise

        scaffold.coding_agents["engineer"].execute, runtime._coding_tasks._delegation.suspend_current = (
            worker,
            delegation_wait,
        )
        async with scaffold.resources():
            first = asyncio.create_task(scaffold.workflow.run("start", workflow="work"))
            await waiting.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            return await scaffold.workflow.run("finalize", workflow="finalize")

    assert asyncio.run(run()).final_output == "finalized"
    assert events == ["stopped"]
    stamp = "2026-11-04T10:00:00+00:00"
    assert tool_outputs(pm.inputs[-1])[-1] == (
        f"[coding agent cancelled] engineer: the scaffold cancelled the brief started {stamp} at {stamp} and "
        "stopped the worker. Partial changes from it may be in the workspace."
    )
    assert f"Coding briefs: `engineer` cancelled at {stamp} (started {stamp}), not yet reported." in str(pm.inputs[2])
    assert "Coding briefs" not in str(pm.inputs[-1])


# docstr-coverage:excused `TODO(AE-397): document test_generated_result_tool_name_collisions_fail_before_model_calls.`
def test_generated_result_tool_name_collisions_fail_before_model_calls(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    edit(drop_in_dir, "scaffold.toml", '"write_file", "rest"', '"write_file", "rest", "engineer_result"')
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[tools.engineer_result]\ntype = "read_file"\n')
    with pytest.raises(InvalidDropInError, match="engineer_result"):
        assemble(drop_in_dir).describe()


# docstr-coverage:excused `TODO(AE-397): document test_codex_stream_delivers_progress_during_rest_and_final_result_to_pi.`
def test_codex_stream_delivers_progress_during_rest_and_final_result_to_pi(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    edit(drop_in_dir, "scaffold.toml", 'type = "scripted"', 'type = "codex"\nsystem_prompt = "prompts/engineer.md"')
    (drop_in_dir / "prompts/engineer.md").write_text("You are the engineer.\n")
    edit(drop_in_dir, "scaffold.toml", 'writes = { "site/NOTE.md" = "done" }\nresponse = "wrote site/NOTE.md"', "")
    pm = ScriptedModel(
        call("engineer", {"brief": "implement"}, "start"),
        call("rest", {"seconds": 10, "reason": "initial estimate"}, "rest1"),
        call("engineer_result", {"wait": False}, "status"),
        call("rest", {"seconds": 30, "reason": "tests need longer"}, "rest2"),
        call("engineer_result", {"wait": True}, "result"),
        say("reviewed"),
    )
    log, waits = [], []  # type: ignore[var-annotated]  # TODO(AE-399)
    telemetry = RecordingTelemetry(log)
    scaffold = assemble(drop_in_dir, {"pm": pm}, telemetry=telemetry)
    fake = FakeCodex([])
    scaffold.coding_agents["engineer"].client_factory = lambda ctx: fake

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        from types import SimpleNamespace

        ready, advance, progressed, finish = (asyncio.Event() for _ in range(4))

        # docstr-coverage:excused `TODO(AE-397): document DelayedTurn.`
        class DelayedTurn:
            # docstr-coverage:excused `TODO(AE-397): document stream.`
            async def stream(self):  # type: ignore[no-untyped-def]  # TODO(AE-398)
                ready.set()
                await advance.wait()
                yield SimpleNamespace(payload=item(COMMAND))
                progressed.set()
                await finish.wait()
                for payload in (usage(1200, 300), item(ANSWER), completed()):
                    yield SimpleNamespace(payload=payload)

        # docstr-coverage:excused `TODO(AE-397): document turn.`
        async def turn(brief, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            fake.thread.turns.append((brief, kwargs))
            return DelayedTurn()

        # docstr-coverage:excused `TODO(AE-397): document sleep.`
        async def sleep(seconds):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            count = len(pm.inputs)
            waits.append(seconds)
            await ready.wait()
            if len(waits) == 1:
                advance.set()
                await progressed.wait()
                assert "record:codex:commandExecution:tool" in log
            else:
                finish.set()
                await asyncio.sleep(0)
            assert len(pm.inputs) == count

        fake.thread.turn = turn  # type: ignore[method-assign]  # TODO(AE-399)
        scaffold.context.sleep = sleep
        return await asyncio.wait_for(scaffold.run(), 3)

    assert asyncio.run(run()).final_output == "reviewed"
    assert waits == [10, 30]
    assert "running" in tool_outputs(pm.inputs[-1])[2].lower()
    assert tool_outputs(pm.inputs[-1])[-1] == "[coding agent completed]\nAdded location; 6 tests pass."
    assert scaffold.context.usage.by_source["engineer"].total_tokens == 1500
    assert [(name, tokens) for name, *_, tokens in telemetry.generations] == [("engineer:usage", 1500), ("engineer", 0)]
    assert len(fake.starts) == 1


# docstr-coverage:excused `TODO(AE-397): document test_rest_allowance_is_shared_between_agents_using_the_same_tool.`
def test_rest_allowance_is_shared_between_agents_using_the_same_tool(drop_in_dir, assemble, slept):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", 'tools = ["read_file"]', 'tools = ["rest"]')
    edit(drop_in_dir, "scaffold.toml", "total_seconds = 90", "total_seconds = 15")
    pm = ScriptedModel(
        call("rest", {"seconds": 10, "reason": "PI"}, "pi-rest"),
        call("reviewer", {"input": "rest"}, "delegate"),
        say("done"),
    )
    reviewer = ScriptedModel(call("rest", {"seconds": 10, "reason": "reviewer"}, "reviewer-rest"), say("done"))
    asyncio.run(assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer}).run())
    assert slept == [10, 5]
    assert "Rest budget left: 0s" in tool_outputs(reviewer.inputs[-1])[0]


# docstr-coverage:excused `TODO(AE-397): document test_drained_results_remain_visible_in_the_next_pi_turn.`
def test_drained_results_remain_visible_in_the_next_pi_turn(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(call("engineer", {"brief": "work"}, "start"), say("first turn"), say("reviewed"))
    scaffold = assemble(drop_in_dir, {"pm": pm})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            await scaffold.workflow.run("start work", workflow="first")
            await scaffold.workflow.run("review the result", workflow="second")

    asyncio.run(run())
    assert "[coding agent completed]" in str(pm.inputs[-1])
    assert "wrote site/NOTE.md" in str(pm.inputs[-1])


# docstr-coverage:excused `TODO(AE-397): document test_uncollected_worker_errors_are_reported_on_drain.`
def test_uncollected_worker_errors_are_reported_on_drain(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(call("engineer", {"brief": "fail"}, "start"), say("finished"))
    scaffold = assemble(drop_in_dir, {"pm": pm})

    # docstr-coverage:excused `TODO(AE-397): document fail.`
    async def fail(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        raise RuntimeError("worker failed before collection")

    scaffold.coding_agents["engineer"].execute = fail
    assert "worker failed before collection" in asyncio.run(scaffold.run()).final_output


# docstr-coverage:excused `TODO(AE-397): document test_result_requires_explicit_wait_argument.`
def test_result_requires_explicit_wait_argument(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    pm = ScriptedModel(call("engineer_result", {}, "invalid"), say("corrected"))
    asyncio.run(assemble(drop_in_dir, {"pm": pm}).run())
    assert "Field required" in tool_outputs(pm.inputs[-1])[0]


def test_parallel_waiters_collect_one_coding_result(
    drop_in_dir: Path, assemble: Callable[[Path], Scaffold], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent waiters must claim the same worker result only once.

    :param drop_in_dir: Temporary SDK configuration.
    :param assemble: Construct the configured scaffold.
    :param monkeypatch: Delay the native result until both collectors are waiting.
    """
    background(drop_in_dir)
    scaffold = assemble(drop_in_dir)
    tasks = scaffold.runtime._coding_tasks
    worker = scaffold.coding_agents["engineer"]

    async def run() -> list[str]:
        """Start both waits before yielding a completed result.

        :returns: Both tool-visible collection reports.
        """
        release = asyncio.Event()
        execute = worker.execute

        async def delayed(brief: str, ctx: RunContext) -> CodingResult:
            """Hold the worker until its waiters have started.

            :param brief: Assignment to execute.
            :param ctx: Run context.
            :returns: Native result.
            """
            await release.wait()
            return await execute(brief, ctx)

        monkeypatch.setattr(worker, "execute", delayed)
        await tasks.run(worker, "measure")
        first = asyncio.create_task(tasks.collect(worker.name, wait=True))
        second = asyncio.create_task(tasks.collect(worker.name, wait=True))
        await asyncio.sleep(0)
        release.set()
        return list(await asyncio.gather(first, second))

    reports = asyncio.run(run())
    assert sum("[coding agent completed]" in report for report in reports) == 1
    assert sum("No uncollected" in report for report in reports) == 1
