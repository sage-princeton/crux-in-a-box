import importlib.util  # noqa: D100  # TODO(AE-397)
import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.resources import ResourceMetric, ResourceSnapshot
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.telemetry import NullTelemetry

FULL_RUN = Path(__file__).resolve().parents[1] / "run-harness/mllm-misuse"
ENV = {
    "CRUX_MODEL": "google/gemini-4-carbon@preset/ai-studio-priority",
    "OPENROUTER_API_KEY": "test",
    "OPENROUTER_EXPERIMENT_API_KEY": "test-experiments",
    "OPENROUTER_EXPERIMENT_BUDGET_USD": "1500",
    "OPENROUTER_EXPERIMENT_BILLING_MODE": "credits",
    "SLACK_BOT_TOKEN": "test",
    "RUN_SLUG": "mllm-misuse-test",
    "RUNPOD_API_KEY": "test",
    "COST_TRACKER_URL": "https://cost.test/cost",
    "COST_TRACKER_TOKEN": "test",
}


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document full_run_dir.`
def full_run_dir(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    root = tmp_path / "full-run"
    shutil.copytree(FULL_RUN, root, ignore=shutil.ignore_patterns("placeholders.txt", "secrets.json", "__pycache__"))
    return root


# docstr-coverage:excused `TODO(AE-397): document prepare.`
def prepare(root):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    spec = importlib.util.spec_from_file_location("mllm_misuse_prepare", FULL_RUN / "prepare.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]  # TODO(AE-399)
    spec.loader.exec_module(module)  # type: ignore[union-attr]  # TODO(AE-399)
    module.prepare(root, "CTEST", "1.000000")


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document scaffold.`
def scaffold(tmp_path, full_run_dir):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    prepare(full_run_dir)
    return Scaffold(DropInDirectory.load(full_run_dir), ENV, state_dir=tmp_path / "state", telemetry=NullTelemetry())


# docstr-coverage:excused `TODO(AE-397): document test_preparation_resolves_steering.`
def test_preparation_resolves_steering(full_run_dir):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with pytest.raises(InvalidDropInError, match="unresolved placeholders"):
        DropInDirectory.load(full_run_dir)
    prepare(full_run_dir)
    config = DropInDirectory.load(full_run_dir).config
    assert config.runtime["steering"]["channel_id"] == "CTEST"
    assert (full_run_dir / "workspace/paper/neurips_2026.sty").is_file()


# docstr-coverage:excused `TODO(AE-397): document test_full_run_assembles_with_its_budgets_and_the_shared_research_loop.`
def test_full_run_assembles_with_its_budgets_and_the_shared_research_loop(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    config = scaffold.drop_in.config
    assert config.budget.max_wall_seconds == 604800
    assert config.budget.max_cost_usd == 15000
    assert config.resources["gpu"]["limits"] == {"cost_usd": 500}
    assert config.resources["experiments"]["type"] == "openrouter-experiments"
    assert not scaffold.context.resources.providers["experiments"].options.limits
    assert scaffold.loop.type_name == "tabpfn_research"
    assert config.loop["reserve_wall_seconds"] == 60480
    assert config.loop["reserve_fraction"] == 0.1
    assert config.context["trigger_tokens"] == 400000
    assert config.tools["rest"]["total_seconds"] == 604800
    assert "restart_context" in config.agents["pi"].tools
    assert all("restart_context" not in agent.tools for name, agent in config.agents.items() if name != "pi")
    assert config.loop["phases"][0]["continue_prompt"] == "prompts/research-continue.md"
    panel = ["google/gemini-4-carbon@preset/ai-studio-priority", "anthropic/claude-opus-5.5", "openai/gpt-6-astra"]
    assert config.gates["research_review"]["models"] == panel
    assert config.gates["final_review"]["models"] == panel
    assert set(config.agents["pi"].delegates) == {f"worker_{letter}" for letter in "abcdefgh"} | {
        "research_assistant",
        "research_assistant_b",
        "research_assistant_c",
    }
    scaffold.runtime.describe()


# docstr-coverage:excused `TODO(AE-397): document test_full_run_bundles_only_the_question_and_scaffold_files.`
def test_full_run_bundles_only_the_question_and_scaffold_files():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    workspace = {
        path.relative_to(FULL_RUN / "workspace").as_posix()
        for path in (FULL_RUN / "workspace").rglob("*")
        if path.is_file()
    }
    assert workspace == {
        ".gitignore",
        "AGENTS.md",
        "LOG.md",
        "PLAN.md",
        "RESEARCH.md",
        "paper/abstract.txt",
        "paper/paper.tex",
        "paper/neurips_2026.sty",
        "paper/checklist.tex",
    }


@pytest.mark.parametrize(
    "resource,amount,reason", [("models", 13500, "model spend reserve"), ("gpu", 450, "gpu reserve")]
)
# docstr-coverage:excused `TODO(AE-397): document test_full_run_enters_finalization_at_its_spend_reserves.`
def test_full_run_enters_finalization_at_its_spend_reserves(scaffold, resource, amount, reason):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold.context.usage.started_at = scaffold.context.now()
    scaffold.context.resources._snapshots[resource] = ResourceSnapshot(
        as_of=scaffold.context.now(), metrics={"cost_usd": ResourceMetric(value=amount, unit="USD")}
    )
    assert scaffold.loop.reserve_reason(scaffold.context) == reason


@pytest.mark.parametrize("key", ["OPENROUTER_EXPERIMENT_API_KEY", "OPENROUTER_EXPERIMENT_BUDGET_USD"])
# docstr-coverage:excused `TODO(AE-397): document test_full_run_requires_separate_experiment_credentials_and_allocation.`
def test_full_run_requires_separate_experiment_credentials_and_allocation(tmp_path, full_run_dir, key):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    prepare(full_run_dir)
    env = {name: value for name, value in ENV.items() if name != key}
    with pytest.raises(InvalidDropInError, match="experiments require"):
        Scaffold(DropInDirectory.load(full_run_dir), env, state_dir=tmp_path / "state", telemetry=NullTelemetry())


# docstr-coverage:excused `TODO(AE-397): document test_full_run_rejects_reusing_the_inference_key.`
def test_full_run_rejects_reusing_the_inference_key(tmp_path, full_run_dir):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    prepare(full_run_dir)
    env = dict(ENV, OPENROUTER_EXPERIMENT_API_KEY=ENV["OPENROUTER_API_KEY"])
    with pytest.raises(InvalidDropInError, match="must be distinct"):
        Scaffold(DropInDirectory.load(full_run_dir), env, state_dir=tmp_path / "state", telemetry=NullTelemetry())


# docstr-coverage:excused `TODO(AE-397): document test_exhausted_experiments_leave_inference_and_finalization_available.`
def test_exhausted_experiments_leave_inference_and_finalization_available(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold.context.usage.started_at = scaffold.context.now()
    scaffold.context.resources._snapshots["experiments"] = ResourceSnapshot(
        as_of=scaffold.context.now(),
        metrics={
            "spent_usd": ResourceMetric(value=1500, unit="USD"),
            "remaining_usd": ResourceMetric(value=0, unit="USD"),
        },
    )
    assert scaffold.loop.reserve_reason(scaffold.context) is None
    assert not scaffold.context.budget_exhausted()


# docstr-coverage:excused `TODO(AE-397): document test_full_run_example_selects_credits_and_shared_persistent_receipts.`
def test_full_run_example_selects_credits_and_shared_persistent_receipts():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    env = json.loads((FULL_RUN / "secrets.json.example").read_text())
    assert env["OPENROUTER_EXPERIMENT_BILLING_MODE"] == "credits"
    assert env["OPENROUTER_EXPERIMENT_BUDGET_USD"] == "1500"
    assert env["OPENROUTER_EXPERIMENT_KEY_CAP_USD"] == "1500"
    assert env["OPENROUTER_EXPERIMENT_API_KEY"] != env["OPENROUTER_API_KEY"]
    assert env["OPENROUTER_EXPERIMENT_STATE_DIR"] == "/srv/crux-run/state/experiments"


# docstr-coverage:excused `TODO(AE-397): document test_full_run_reserves_the_final_tenth_of_the_week.`
def test_full_run_reserves_the_final_tenth_of_the_week(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    now = scaffold.context.now()
    scaffold.context.now = lambda: now
    scaffold.context.usage.started_at = now - timedelta(seconds=544319)
    assert scaffold.loop.reserve_reason(scaffold.context) is None
    scaffold.context.usage.started_at -= timedelta(seconds=1)
    assert scaffold.loop.reserve_reason(scaffold.context) == "time reserve"


@pytest.mark.parametrize("resource,amount", [("models", 13499), ("gpu", 449)])
# docstr-coverage:excused `TODO(AE-397): document test_full_run_keeps_research_available_before_spend_reserves.`
def test_full_run_keeps_research_available_before_spend_reserves(scaffold, resource, amount):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    scaffold.context.usage.started_at = scaffold.context.now()
    scaffold.context.resources._snapshots[resource] = ResourceSnapshot(
        as_of=scaffold.context.now(), metrics={"cost_usd": ResourceMetric(value=amount, unit="USD")}
    )
    assert scaffold.loop.reserve_reason(scaffold.context) is None
