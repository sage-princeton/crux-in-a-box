import asyncio  # noqa: D100  # TODO(AE-397)
from datetime import UTC, datetime, timedelta

import pytest
from agents.run_config import CallModelData, ModelInputData
from pydantic import ValidationError

from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.loop import RunState, StateFile
from crux_scaffold.resources import (
    RESOURCE_PROVIDERS,
    ResourceMetric,
    ResourceOptions,
    ResourceProvider,
    ResourceSnapshot,
)
from crux_scaffold.tools import TOOLS, Arguments
from crux_scaffold.usage import Budget, UsageLedger

from scripted import ScriptedModel, call, say

START = datetime(2026, 10, 15, tzinfo=UTC)


@RESOURCE_PROVIDERS.register
# docstr-coverage:excused `TODO(AE-397): document ScriptedResource.`
class ScriptedResource(ResourceProvider):
    type_name = "scripted-resource"
    Options = ResourceOptions

    # docstr-coverage:excused `TODO(AE-397): document read.`
    async def read(self, ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return ResourceSnapshot(
            as_of=ctx.now(),
            metrics={
                "cost_usd": ResourceMetric(value=ctx.usage.total_tokens / 100, unit="USD"),
                "total_tokens": ResourceMetric(value=ctx.usage.total_tokens, unit="tokens"),
            },
        )


# docstr-coverage:excused `TODO(AE-397): document configure.`
def configure(root, text):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (root / "scaffold.toml").open("a") as config:
        config.write("\n" + text + "\n")


# docstr-coverage:excused `TODO(AE-397): document test_every_call_gets_current_budget_and_coding_usage_without_history_accumulation.`
def test_every_call_gets_current_budget_and_coding_usage_without_history_accumulation(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, '[resources.models]\ntype = "scripted-resource"')
    pm = ScriptedModel(call("engineer", {"brief": "code"}, "p1"), say("done"))
    scaffold = assemble(drop_in_dir, {"pm": pm})
    scaffold.context.now = lambda: START
    asyncio.run(scaffold.run())
    assert len(pm.instructions) == 2
    assert all("<resource_status>" not in instructions for instructions in pm.instructions)
    assert all(str(items).count("<resource_status>") == 1 for items in pm.inputs)
    assert "total tokens: 0" in pm.inputs[0][-1]["content"]
    assert "total tokens: 165" in pm.inputs[1][-1]["content"]
    assert "model spend: 1.650000 USD" in pm.inputs[1][-1]["content"]
    assert "elapsed time: 0s" in pm.inputs[0][-1]["content"]


# docstr-coverage:excused `TODO(AE-397): document test_context_trimming_cannot_remove_status_and_delegates_receive_it.`
def test_context_trimming_cannot_remove_status_and_delegates_receive_it(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    reviewer = ScriptedModel(say("fine"))
    pm = ScriptedModel(
        [call("reviewer", {"brief": "review"}, "p1"), call("delegate_inbox", {"wait_seconds": 5}, "p2")], say("done")
    )
    scaffold = assemble(drop_in_dir, {"pm": pm, "reviewer": reviewer})
    scaffold.strategy.select = lambda items: items[-1:]
    asyncio.run(scaffold.run())
    assert reviewer.instructions[0].startswith("You are the reviewer.")
    assert reviewer.inputs[0][-1]["role"] == "user"
    assert "<resource_status>" in reviewer.inputs[0][-1]["content"]
    assert "total tokens: 15" in reviewer.inputs[0][-1]["content"]


# docstr-coverage:excused `TODO(AE-397): document test_changing_resources_appends_user_status_after_unchanged_prefix.`
def test_changing_resources_appends_user_status_after_unchanged_prefix(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold = assemble(drop_in_dir)
    scaffold.runtime.build()
    history = [
        {"role": "developer", "content": "standing context"},
        {"role": "user", "content": "question"},
        {"type": "function_call", "name": "read_file", "arguments": "{}", "call_id": "c1"},
        {"type": "function_call_output", "call_id": "c1", "output": "evidence"},
    ]
    data = CallModelData(
        ModelInputData(input=history, instructions="fixed instructions"),  # type: ignore[arg-type]  # TODO(AE-399)
        scaffold.runtime.inventory.agents["pm"],
        scaffold.context,
    )

    # docstr-coverage:excused `TODO(AE-397): document check.`
    async def check():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        first = await scaffold.runtime._select_input(data)
        scaffold.context.usage.add("pm", 100, 50)
        second = await scaffold.runtime._select_input(data)
        assert first.instructions == second.instructions == "fixed instructions"
        assert first.input[:-1] == second.input[:-1] == history
        assert first.input[-1]["role"] == second.input[-1]["role"] == "user"
        assert "total tokens: 0" in first.input[-1]["content"]
        assert "total tokens: 150" in second.input[-1]["content"]
        assert str(history).count("<resource_status>") == 0

    asyncio.run(check())


# docstr-coverage:excused `TODO(AE-397): document test_unavailable_and_stale_measurements_reach_the_model.`
def test_unavailable_and_stale_measurements_reach_the_model(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, '[resources.models]\ntype = "scripted-resource"\nlimits = { cost_usd = 2 }')
    scaffold = assemble(drop_in_dir)
    scaffold.context.now = lambda: START
    provider = scaffold.context.resources.providers["models"]
    read = provider.read
    attempts = iter([False, True, False])

    # docstr-coverage:excused `TODO(AE-397): document intermittent.`
    async def intermittent(ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        if not next(attempts):
            raise RuntimeError("measurement unavailable")
        return await read(ctx)

    provider.read = intermittent
    scaffold.runtime.build()
    data = CallModelData(
        ModelInputData(input=[{"role": "user", "content": "question"}], instructions="fixed"),
        scaffold.runtime.inventory.agents["pm"],
        scaffold.context,
    )

    # docstr-coverage:excused `TODO(AE-397): document check.`
    async def check():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        unavailable = await scaffold.runtime._select_input(data)
        fresh = await scaffold.runtime._select_input(data)
        stale = await scaffold.runtime._select_input(data)
        assert "measurements unavailable; usage is unknown" in unavailable.input[-1]["content"]
        assert "remaining unknown" in unavailable.input[-1]["content"]
        assert "models: fresh" in fresh.input[-1]["content"]
        assert "models: stale" in stale.input[-1]["content"]
        assert "retaining last successful measurements" in stale.input[-1]["content"]
        assert unavailable.input[:-1] == fresh.input[:-1] == stale.input[:-1]

    asyncio.run(check())


# docstr-coverage:excused `TODO(AE-397): document test_on_demand_tool_refreshes_the_same_resource_report.`
def test_on_demand_tool_refreshes_the_same_resource_report(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, '[resources.models]\ntype = "scripted-resource"')
    scaffold = assemble(drop_in_dir)
    scaffold.context.usage.started_at = START
    scaffold.context.now = lambda: START + timedelta(seconds=15)
    scaffold.context.usage.add("engineer", 100, 50)
    report = asyncio.run(TOOLS.create("budget_status", {}).invoke(scaffold.context, Arguments()))
    assert "elapsed time: 15s" in report
    assert "model spend: 1.500000 USD" in report
    assert "models" in report


@pytest.mark.parametrize("setting", ["max_wall_seconds = 10", "max_cost_usd = 1"])
# docstr-coverage:excused `TODO(AE-397): document test_limits_stop_before_next_iteration_and_restart_keeps_start.`
def test_limits_stop_before_next_iteration_and_restart_keeps_start(drop_in_dir, assemble, tmp_path, setting):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, '[resources.models]\ntype = "scripted-resource"\n[budget]\n' + setting)
    state = RunState(usage=UsageLedger(started_at=START))
    state.usage.add("engineer", 100, 50)
    StateFile(tmp_path / "state").save(state)
    pm = ScriptedModel()
    scaffold = assemble(drop_in_dir, {"pm": pm})
    scaffold.context.now = lambda: START + timedelta(seconds=20)
    assert asyncio.run(scaffold.run()).status == "budget_exhausted"
    assert pm.instructions == []
    assert StateFile(tmp_path / "state").load().usage.started_at == START


# docstr-coverage:excused `TODO(AE-397): document test_start_and_usage_are_saved_even_when_first_turn_is_interrupted.`
def test_start_and_usage_are_saved_even_when_first_turn_is_interrupted(drop_in_dir, assemble, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold = assemble(drop_in_dir)
    scaffold.context.now = lambda: START

    # docstr-coverage:excused `TODO(AE-397): document interrupted.`
    async def interrupted(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        assert StateFile(tmp_path / "state").load().usage.started_at == START
        scaffold.context.usage.add("pm", 10, 5)
        raise asyncio.CancelledError

    scaffold.runtime.build()
    monkeypatch.setattr(type(scaffold.workflow.orchestrator()), "run", interrupted)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scaffold.run())
    saved = StateFile(tmp_path / "state").load().usage
    assert saved.started_at == START and saved.total_tokens == 15


# docstr-coverage:excused `TODO(AE-397): document test_resource_limits_stop_the_loop.`
def test_resource_limits_stop_the_loop(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, '[resources.api]\ntype = "scripted-resource"\nlimits = { cost_usd = 0 }')
    scaffold = assemble(drop_in_dir)
    assert asyncio.run(scaffold.run()).status == "budget_exhausted"


# docstr-coverage:excused `TODO(AE-397): document test_model_budget_requires_a_declared_provider.`
def test_model_budget_requires_a_declared_provider(drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    configure(drop_in_dir, "[budget]\nmax_cost_usd = 1")
    with pytest.raises(InvalidDropInError, match="model_resource"):
        assemble(drop_in_dir)


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_cost_usd", -1),
        ("max_cost_usd", float("nan")),
        ("max_wall_seconds", float("inf")),
        ("max_total_tokens", -1),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_invalid_limits_are_rejected.`
def test_invalid_limits_are_rejected(field, value):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(ValidationError):
        Budget(**{field: value})


# docstr-coverage:excused `TODO(AE-397): document test_remote_and_local_tokens_are_not_added.`
def test_remote_and_local_tokens_are_not_added():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    ledger = UsageLedger(started_at=START)
    ledger.add("pm", 100, 50)
    budget = Budget(max_total_tokens=200)  # type: ignore[call-arg]  # TODO(AE-399)
    assert not budget.exhausted(ledger, reported_tokens=150)
    assert budget.exhausted(ledger, reported_tokens=200)
