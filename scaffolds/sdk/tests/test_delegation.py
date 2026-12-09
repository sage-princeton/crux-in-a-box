import asyncio  # noqa: D100  # TODO(AE-397)
import json
from contextvars import Context

import pytest
from agents.tool_context import ToolContext
from test_background_coding import background

from crux_scaffold.coding_agents import CodingResult
from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter
from crux_scaffold.usage import TokenUsage

from drop_ins import edit
from scripted import ScriptedModel, call, current_task, say, tool_outputs


# docstr-coverage:excused `TODO(AE-397): document limits.`
def limits(root, concurrent=None, depth=None):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (root / "scaffold.toml").open("a") as config:
        config.write("\n[delegation]\n")
        if concurrent is not None:
            config.write(f"max_concurrent = {concurrent}\n")
        if depth is not None:
            config.write(f"max_depth = {depth}\n")


@pytest.mark.parametrize("concurrent", [None, 1, 2])
# docstr-coverage:excused `TODO(AE-397): document test_nested_parallel_children_finish_even_with_one_slot.`
def test_nested_parallel_children_finish_even_with_one_slot(drop_in_dir, assemble, concurrent):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = 4\ndelegates = ["engineer"]')
    edit(
        drop_in_dir,
        "scaffold.toml",
        'description = "Reviews a change and reports problems."',
        'description = "Reviews a change and reports problems."\nworkspace_context = ["REVIEW.md"]',
    )
    (drop_in_dir / "workspace/REVIEW.md").write_text("Review standing context.")
    limits(drop_in_dir, concurrent, 2)
    reviewer = ScriptedModel(
        [
            call("engineer", {"brief": "first"}, "r1"),
            call("engineer", {"brief": "second"}, "r2"),
        ],
        say("reviewed"),
    )
    pm = ScriptedModel(call("reviewer", {"input": "review"}, "p1"), say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return await asyncio.wait_for(scaffold.run(), 2)

    assert asyncio.run(exercise()).final_output == "done"
    assert list(map(current_task, scaffold.coding_agents["engineer"].briefs)) == ["first", "second"]
    assert len(tool_outputs(reviewer.inputs[-1])) == 2
    assert "Review standing context." in str(reviewer.inputs[0])
    assert scaffold.context.usage.by_source["reviewer"].requests == 2


@pytest.mark.parametrize("concurrent", [None, 1, 2])
# docstr-coverage:excused `TODO(AE-397): document test_concurrency_is_shared_across_sibling_callers.`
def test_concurrency_is_shared_across_sibling_callers(drop_in_dir, assemble, monkeypatch, concurrent):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = 4\ndelegates = ["engineer"]')
    edit(
        drop_in_dir,
        "scaffold.toml",
        'delegates = ["engineer", "reviewer"]',
        'delegates = ["engineer", "reviewer", "other"]',
    )
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write(
            '\n[agents.other]\npersona = "personas/reviewer.md"\ndescription = "Another caller"\n'
            'delegates = ["engineer"]\n'
        )
    limits(drop_in_dir, concurrent)
    pm = ScriptedModel(
        [
            call("reviewer", {"input": "first"}, "p1"),
            call("other", {"input": "second"}, "p2"),
            call("engineer", {"brief": "direct"}, "p3"),
        ],
        say("done"),
    )
    reviewer = ScriptedModel(call("engineer", {"brief": "first nested"}, "r1"), say("ok"))
    other = ScriptedModel(call("engineer", {"brief": "second nested"}, "r2"), say("ok"))
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer, "other": other})

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        started = asyncio.Queue()  # type: ignore[var-annotated]  # TODO(AE-399)
        release = asyncio.Semaphore(0)
        active = peak = 0

        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            started.put_nowait(current_task(brief))
            try:
                await release.acquire()
                return CodingResult(completed=True, final_response="finished", usage=TokenUsage())
            finally:
                active -= 1

        monkeypatch.setattr(scaffold.coding_agents["engineer"], "execute", execute)
        run = asyncio.create_task(scaffold.run())
        expected_peak = concurrent or 3
        for _ in range(expected_peak):
            await started.get()
        assert started.empty()
        for i in range(3):
            release.release()
            if i + expected_peak < 3:
                await started.get()
        assert (await run).final_output == "done"
        assert active == 0
        assert peak == expected_peak

    asyncio.run(asyncio.wait_for(exercise(), 2))


@pytest.mark.parametrize("concurrent", [1, 2, 3])
# docstr-coverage:excused `TODO(AE-397): document test_parents_reacquire_capacity_before_resuming.`
def test_parents_reacquire_capacity_before_resuming(concurrent):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    limiter = DelegationLimiter(concurrent)

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        active = peak = 0

        # docstr-coverage:excused `TODO(AE-397): document step.`
        async def step():  # type: ignore[no-untyped-def]  # TODO(AE-398)
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1

        # docstr-coverage:excused `TODO(AE-397): document branch.`
        async def branch(depth):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            async with limiter.slot():
                await step()
                if depth:
                    await asyncio.gather(*(branch(depth - 1) for _ in range(3)))
                await step()

        await asyncio.gather(*(branch(2) for _ in range(3)))
        assert peak == concurrent
        assert active == 0

    asyncio.run(asyncio.wait_for(exercise(), 2))


# docstr-coverage:excused `TODO(AE-397): document test_cancelling_a_queued_delegate_does_not_steal_capacity.`
def test_cancelling_a_queued_delegate_does_not_steal_capacity():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    limiter = DelegationLimiter(1)

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        entered = []

        # docstr-coverage:excused `TODO(AE-397): document queued.`
        async def queued(name):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            async with limiter.slot():
                entered.append(name)

        async with limiter.slot():
            cancelled = asyncio.create_task(queued("cancelled"), context=Context())
            remaining = asyncio.create_task(queued("remaining"), context=Context())
            await asyncio.sleep(0)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            assert entered == []
        await remaining
        assert entered == ["remaining"]
        await queued("after")

    asyncio.run(asyncio.wait_for(exercise(), 2))


# docstr-coverage:excused `TODO(AE-397): document test_nested_cancellation_does_not_wait_for_unrelated_work.`
def test_nested_cancellation_does_not_wait_for_unrelated_work(drop_in_dir, assemble, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = 4\ndelegates = ["engineer"]')
    limits(drop_in_dir, 1)
    reviewer = ScriptedModel(call("engineer", {"brief": "nested"}, "r1"), say("ok"))
    scaffold = assemble(drop_in_dir, {"reviewer": reviewer})
    scaffold.runtime.build()
    tools = {tool.name: tool for tool in scaffold.runtime.inventory.agents["pm"].tools}

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        started = asyncio.Queue()  # type: ignore[var-annotated]  # TODO(AE-399)
        release = asyncio.Event()

        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            started.put_nowait(current_task(brief))
            await release.wait()
            return CodingResult(completed=True, final_response="ok", usage=TokenUsage())

        monkeypatch.setattr(scaffold.coding_agents["engineer"], "execute", execute)

        # docstr-coverage:excused `TODO(AE-397): document invoke.`
        async def invoke(name, args):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            raw = json.dumps(args)
            context = ToolContext(context=scaffold.context, tool_name=name, tool_call_id="test", tool_arguments=raw)
            return await tools[name].on_invoke_tool(context, raw)

        parent = asyncio.create_task(invoke("reviewer", {"input": "review"}))
        assert await started.get() == "nested"
        unrelated = asyncio.create_task(invoke("engineer", {"brief": "unrelated"}))
        await asyncio.sleep(0)
        parent.cancel()
        with pytest.raises(asyncio.CancelledError):
            await parent
        assert await started.get() == "unrelated"
        assert not unrelated.done()
        release.set()
        assert "ok" in await unrelated
        assert "ok" in await invoke("engineer", {"brief": "after"})

    asyncio.run(asyncio.wait_for(exercise(), 2))


@pytest.mark.parametrize("delegate", ["engineer", "reviewer"])
@pytest.mark.parametrize("ending", ["cancel", "timeout", "error", "success"])
# docstr-coverage:excused `TODO(AE-397): document test_slots_are_released_after_every_exit.`
def test_slots_are_released_after_every_exit(drop_in_dir, assemble, monkeypatch, delegate, ending):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    limits(drop_in_dir, 1)
    started = asyncio.Event()
    release = asyncio.Event()
    attempts = 0

    # docstr-coverage:excused `TODO(AE-397): document work.`
    async def work():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            started.set()
            await release.wait()
            if ending == "error":
                raise RuntimeError("worker failed")

    # docstr-coverage:excused `TODO(AE-397): document BlockingModel.`
    class BlockingModel(ScriptedModel):
        # docstr-coverage:excused `TODO(AE-397): document get_response.`
        async def get_response(self, *args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            await work()
            return await super().get_response(*args, **kwargs)

    scaffold = assemble(drop_in_dir, {"reviewer": BlockingModel(say("ok"), say("ok"), say("ok"))})

    # docstr-coverage:excused `TODO(AE-397): document execute.`
    async def execute(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        await work()
        return CodingResult(completed=True, final_response="ok", usage=TokenUsage())

    monkeypatch.setattr(scaffold.coding_agents["engineer"], "execute", execute)
    scaffold.runtime.build()
    tool = next(tool for tool in scaffold.runtime.inventory.agents["pm"].tools if tool.name == delegate)
    raw = json.dumps({"brief" if delegate == "engineer" else "input": "work"})

    # docstr-coverage:excused `TODO(AE-397): document invoke.`
    async def invoke():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        context = ToolContext(context=scaffold.context, tool_name=delegate, tool_call_id="test", tool_arguments=raw)
        return await tool.on_invoke_tool(context, raw)

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        # docstr-coverage:excused `TODO(AE-397): document first_call.`
        async def first_call():  # type: ignore[no-untyped-def]  # TODO(AE-398)
            if ending == "timeout":
                async with asyncio.timeout(0.02):
                    return await invoke()
            return await invoke()

        first = asyncio.create_task(first_call())
        await started.wait()
        second = asyncio.create_task(invoke())
        await asyncio.sleep(0)
        assert attempts == 1
        if ending == "cancel":
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
        elif ending == "timeout":
            with pytest.raises(TimeoutError):
                await first
        else:
            release.set()
            if ending == "error" and delegate == "engineer":
                with pytest.raises(RuntimeError, match="worker failed"):
                    await first
            else:
                result = await first
                assert ("worker failed" if ending == "error" else "ok") in result
        assert "ok" in await second
        assert "ok" in await invoke()
        assert attempts == 3

    asyncio.run(asyncio.wait_for(exercise(), 2))


@pytest.mark.parametrize("concurrent", [1, 2])
@pytest.mark.parametrize("collect", [False, True])
# docstr-coverage:excused `TODO(AE-397): document test_background_workers_share_capacity_with_their_waiting_parent.`
def test_background_workers_share_capacity_with_their_waiting_parent(  # type: ignore[no-untyped-def]  # TODO(AE-398)
    drop_in_dir, assemble, monkeypatch, concurrent, collect
):
    background(drop_in_dir)
    limits(drop_in_dir, concurrent, 2)
    edit(drop_in_dir, "scaffold.toml", "max_turns = 4", 'max_turns = 4\ndelegates = ["engineer", "other_engineer"]')
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[coding_agents.other_engineer]\ntype = "scripted"\ndescription = "Another worker"\n')
    turns = [[call(name, {"brief": name}, name) for name in ("engineer", "other_engineer")]]
    if collect:
        turns.append(
            [call(name + "_result", {"wait": True}, name + "-result") for name in ("engineer", "other_engineer")]
        )
    reviewer = ScriptedModel(*turns, say("reviewed"))
    pm = ScriptedModel(call("reviewer", {"input": "review"}, "review"), say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        active = peak = 0
        finished = []
        active_workers = asyncio.Barrier(concurrent)

        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await active_workers.wait()
                finished.append(current_task(brief))
                return CodingResult(completed=True, final_response=brief, usage=TokenUsage(requests=1))
            finally:
                active -= 1

        for worker in scaffold.coding_agents.values():
            monkeypatch.setattr(worker, "execute", execute)
        assert (await scaffold.run()).status == "completed"
        assert sorted(finished) == ["engineer", "other_engineer"]
        assert peak == concurrent
        assert active == scaffold.runtime._coding_tasks._delegation._active == 0

    asyncio.run(asyncio.wait_for(exercise(), 2))


@pytest.mark.parametrize("ending", ["error", "cancel", "timeout"])
# docstr-coverage:excused `TODO(AE-397): document test_background_cleanup_releases_running_and_queued_slots.`
def test_background_cleanup_releases_running_and_queued_slots(drop_in_dir, assemble, monkeypatch, ending):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    background(drop_in_dir)
    limits(drop_in_dir, 1)
    edit(
        drop_in_dir,
        "scaffold.toml",
        'delegates = ["engineer", "reviewer"]',
        'delegates = ["engineer", "other_engineer", "reviewer"]',
    )
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[coding_agents.other_engineer]\ntype = "scripted"\ndescription = "Another worker"\n')
    pm = ScriptedModel([call(name, {"brief": name}, name) for name in ("engineer", "other_engineer")])
    scaffold = assemble(drop_in_dir, {"pm": pm})

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        started = asyncio.Event()
        calls = []

        # docstr-coverage:excused `TODO(AE-397): document execute.`
        async def execute(brief, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            calls.append(current_task(brief))
            started.set()
            await asyncio.Event().wait()

        respond = pm.get_response

        # docstr-coverage:excused `TODO(AE-397): document response.`
        async def response(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            if pm.inputs:
                await started.wait()
                assert len(calls) == 1
                assert set(scaffold.runtime._coding_tasks._tasks) == {"engineer", "other_engineer"}
                if ending == "error":
                    raise RuntimeError("model failed")
                if ending == "cancel":
                    asyncio.current_task().cancel()  # type: ignore[union-attr]  # TODO(AE-399)
                elif ending == "timeout":
                    run_timeout.reschedule(asyncio.get_running_loop().time())
                await asyncio.Event().wait()
            return await respond(*args, **kwargs)

        for worker in scaffold.coding_agents.values():
            monkeypatch.setattr(worker, "execute", execute)
        monkeypatch.setattr(pm, "get_response", response)
        expected = {"error": RuntimeError, "cancel": asyncio.CancelledError, "timeout": TimeoutError}[ending]
        with pytest.raises(expected):
            async with asyncio.timeout(None) as run_timeout:
                await scaffold.run()
        assert len(calls) == 1
        assert scaffold.runtime.coding_status().count("cancelled at") == 2
        assert scaffold.runtime._coding_tasks._delegation._active == 0
        async with scaffold.runtime._coding_tasks._delegation.slot():
            assert scaffold.runtime._coding_tasks._delegation._active == 1

    asyncio.run(asyncio.wait_for(exercise(), 2))
