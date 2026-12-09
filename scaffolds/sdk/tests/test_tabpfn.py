import asyncio  # noqa: D100  # TODO(AE-397)
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from agents import Agent
from agents.run_config import CallModelData, ModelInputData
from test_blind_review import submission_pdf

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.gates import GateContext, GateResult
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.scaffold import Scaffold
from crux_scaffold.telemetry import NullTelemetry

from scripted import ScriptedModel, call, say

EXAMPLE = Path(__file__).resolve().parents[1] / "run-harness/tabpfn-full"
ENV = {
    "CRUX_MODEL": "google/gemini-4-carbon@preset/ai-studio-priority",
    "CRUX_REASONING_EFFORT": "high",
    "OPENROUTER_API_KEY": "test",
    "RUN_SLUG": "tabpfn-test",
    "SLACK_BOT_TOKEN": "test",
    "COST_TRACKER_URL": "https://cost.test/cost",
    "COST_TRACKER_TOKEN": "test",
    "RUNPOD_API_KEY": "test",
}


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document scaffold.`
def scaffold(tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    root = tmp_path / "tabpfn"
    shutil.copytree(EXAMPLE, root)
    path = root / "scaffold.toml"
    path.write_text(path.read_text().replace("{{SLACK_CHANNEL_ID}}", "CTEST").replace("{{SLACK_AFTER_TS}}", "0"))
    return Scaffold(DropInDirectory.load(root), ENV, state_dir=tmp_path / "state", telemetry=NullTelemetry())


# docstr-coverage:excused `TODO(AE-397): document submit.`
def submit(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    workspace = scaffold.context.workspace
    workspace.write_file("paper/abstract.txt", "A test manuscript.")
    workspace.write_file("paper/paper.aux", r"\newlabel{crux:main-end}{{1}{1}}")
    path = workspace.root / "paper/paper.pdf"
    path.write_bytes(submission_pdf())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    workspace.write_file("REVIEW_REQUEST.json", json.dumps({"paper_sha256": digest}))
    return digest


# docstr-coverage:excused `TODO(AE-397): document gate_context.`
def gate_context(scaffold, phase="research"):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return GateContext(scaffold.context, scaffold.drop_in, scaffold.reviewer, phase, 1, "PRIVATE author output")


# docstr-coverage:excused `TODO(AE-397): document test_only_requested_resource_caps.`
def test_only_requested_resource_caps(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    config = scaffold.drop_in.config
    assert config.budget.max_wall_seconds == 7 * 24 * 60 * 60
    assert config.budget.max_cost_usd == 15_000
    assert config.budget.max_total_tokens is None
    assert config.delegation.max_concurrent is config.delegation.max_depth is None
    assert config.runtime["max_turns"] == "unlimited"
    assert all(p.max_iterations == "unlimited" for p in scaffold.loop.options.phases)
    assert all(g.options.max_turns == "unlimited" for g in scaffold.loop.gates.values())
    assert config.resources["gpu"]["limits"] == {"cost_usd": 1_000}
    assert "run_shell" in config.agents["pi"].tools


# docstr-coverage:excused `TODO(AE-397): document test_carbon_provider_and_context_build_without_openai_credentials.`
def test_carbon_provider_and_context_build_without_openai_credentials(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    assert "OPENAI_API_KEY" not in scaffold.context.env
    description = scaffold.runtime.describe()
    assert description[0] == "model provider openai-compatible (responses)"
    assert scaffold.strategy.type_name == "compaction"
    assert scaffold.runtime.inventory.connections.connection.provider is not None
    workers = {f"worker_{letter}" for letter in "abcdefgh"}
    assistants = {"research_assistant", "research_assistant_b", "research_assistant_c"}
    assert set(scaffold.coding_agents) == workers
    assert set(scaffold.drop_in.config.agents) == {"pi"} | assistants
    assert set(scaffold.drop_in.config.agents["pi"].delegates) == workers | assistants
    tools = {tool.name for tool in scaffold.runtime.inventory.agents["pi"].tools}
    assert workers | assistants | {"delegate_inbox"} <= tools
    assert not {f"{name}_result" for name in workers | assistants} & tools
    assert scaffold.context.model == "google/gemini-4-carbon@preset/ai-studio-priority"
    assert scaffold.context.reasoning_effort == "high"


# docstr-coverage:excused `TODO(AE-397): document test_carbon_provisioning_accepts_plain_model_for_codex.`
def test_carbon_provisioning_accepts_plain_model_for_codex():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    script = EXAMPLE.parents[3] / "devops/ec2-workspaces/sdk_config.py"
    result = subprocess.run(
        [sys.executable, str(script), "--model-provider", "openrouter", "--model", ENV["CRUX_MODEL"]],
        input=(EXAMPLE / "scaffold.toml").read_text(),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "api_key_env": "OPENROUTER_API_KEY",
        "coding_agent": "codex",
        "codex_base_url": "https://openrouter.ai/api/v1",
        "codex_api_key_env": "OPENROUTER_API_KEY",
    }


# docstr-coverage:excused `TODO(AE-397): document test_unrequested_or_invalid_paper_never_calls_reviewer.`
def test_unrequested_or_invalid_paper_never_calls_reviewer(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        pytest.fail("Reviewer must not run")

    scaffold.reviewer = SimpleNamespace(judge=judge)
    gate = scaffold.loop.gates["research_review"]
    assert not asyncio.run(gate.check(gate_context(scaffold))).passed
    submit(scaffold)
    scaffold.context.workspace.write_file("paper/abstract.txt", "word " * 201)
    assert "abstract" in asyncio.run(gate.check(gate_context(scaffold))).feedback.lower()


PANEL = ["google/gemini-4-carbon@preset/ai-studio-priority", "anthropic/claude-opus-5.5", "openai/gpt-6-astra"]


def script_panel(scaffold, *passed, rounds=1):  # type: ignore[no-untyped-def]  # noqa: DOC101, DOC103, DOC106, DOC107, DOC201  # TODO(AE-397, AE-398)
    """One scripted judge per panel model: each reads page 1, then returns its verdict."""
    judges = {}
    for model, accept in zip(PANEL, passed, strict=True):
        overall = 5 if accept else 2
        verdict = Verdict(
            passed=accept,
            next_prompt=None,
            feedback=f"Overall: {overall}\n\nSCORES quality=3 "
            f"clarity=2 significance=3 originality=3 overall={overall} confidence=4 path=revise",
        )
        turns = [call("read_pdf", {"path": "submission.pdf", "page": 1}, "pdf"), say(verdict.model_dump_json())]
        judges[model] = ScriptedModel(*turns * rounds)
    scaffold.runtime.inventory.connections.connection.models.update(judges)
    return judges


# docstr-coverage:excused `TODO(AE-397): document test_both_review_gates_use_the_three_model_panel.`
def test_both_review_gates_use_the_three_model_panel(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    for name in ("research_review", "final_review"):
        assert scaffold.loop.gates[name].options.models == PANEL


# docstr-coverage:excused `TODO(AE-397): document test_review_is_a_blind_archived_cached_panel_bound_to_pdf.`
def test_review_is_a_blind_archived_cached_panel_bound_to_pdf(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    digest = submit(scaffold)
    workspace = scaffold.context.workspace
    workspace.write_file("REVIEW_REQUEST.json", json.dumps({"paper_sha256": digest, "direction": "dir1 | test"}))
    judges = script_panel(scaffold, True, False, True)
    gate = scaffold.loop.gates["research_review"]
    result = asyncio.run(gate.check(gate_context(scaffold)))
    assert result.passed
    assert result.feedback.startswith("Panel review: 2 of 3 reviewers recommend acceptance; 2 are needed.")
    assert asyncio.run(gate.check(gate_context(scaffold))).passed  # cached: no judge runs again
    assert all(len(judge.inputs) == 2 for judge in judges.values())
    received = str([judge.inputs for judge in judges.values()])
    assert "PRIVATE" not in received and "data:image/png;base64," in received
    archived = list((scaffold.context.state_dir / "tabpfn/reviews").glob("*.json"))
    assert len(archived) == 1
    record = json.loads(archived[0].read_text())
    assert record["paper_sha256"] == digest
    assert record["panel"] == [
        {"reviewer": number, "model": model, "completed": True, "passed": accept}
        for number, (model, accept) in enumerate(zip(PANEL, (True, False, True)), 1)
    ]
    # The authors see every review; which model wrote which stays in the state directory.
    published = json.loads(workspace.read_file(f"reviews/{archived[0].name}"))
    assert published == {"paper_sha256": digest, "verdict": record["verdict"]}
    status = workspace.read_file("REVIEW_STATUS.json")
    assert not any(model in status for model in PANEL) and "panel" not in json.loads(status)
    # One history row per distinct review, kept in the state directory and rendered for the PI.
    history = json.loads((scaffold.context.state_dir / "tabpfn/review_history.json").read_text())
    assert len(history) == 1 and history[0]["direction"] == "dir1 | test"
    assert history[0]["reviewers"][1] == {
        "quality": 3,
        "clarity": 2,
        "significance": 3,
        "originality": 3,
        "overall": 2,
        "confidence": 4,
        "path": "revise",
    }
    table = workspace.read_file("REVIEW_HISTORY.md")
    assert "dir1 / test" in table and "5, 2, 5" in table and not any(model in table for model in PANEL)
    workspace.write_file("REVIEW_REQUEST.json", json.dumps({"paper_sha256": "old"}))
    assert not asyncio.run(gate.check(gate_context(scaffold))).passed


# docstr-coverage:excused `TODO(AE-397): document test_a_panel_with_a_failed_reviewer_decides_but_is_reviewed_again.`
def test_a_panel_with_a_failed_reviewer_decides_but_is_reviewed_again(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    submit(scaffold)
    judges = script_panel(scaffold, True, True, False, rounds=2)
    judge = scaffold.reviewer.judge

    # docstr-coverage:excused `TODO(AE-397): document failing.`
    async def failing(*args, model=None, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        if model == PANEL[1]:
            raise RuntimeError("provider unavailable")
        return await judge(*args, model=model, **kwargs)

    scaffold.reviewer = SimpleNamespace(judge=failing)
    gate = scaffold.loop.gates["research_review"]
    for _ in range(2):
        result = asyncio.run(gate.check(gate_context(scaffold)))
        assert not result.passed
        assert "## Reviewer 2 (did not complete: RuntimeError)" in result.feedback
    assert not list((scaffold.context.state_dir / "tabpfn/reviews").glob("*.json"))
    assert len(judges[PANEL[0]].inputs) == len(judges[PANEL[2]].inputs) == 4


@pytest.mark.parametrize("harness", ["tabpfn-full", "contrastive-rl-full"])
@pytest.mark.parametrize("formatting", ["inline", "multiline", "table", "bold_values"])
# docstr-coverage:excused `TODO(AE-397): document test_latest_review_survives_compaction.`
def test_latest_review_survives_compaction(tmp_path, harness, formatting):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    root = tmp_path / harness
    shutil.copytree(EXAMPLE.parent / harness, root)
    config = root / "scaffold.toml"
    config.write_text(config.read_text().replace("{{SLACK_CHANNEL_ID}}", "CTEST").replace("{{SLACK_AFTER_TS}}", "0"))
    scaffold = Scaffold(DropInDirectory.load(root), ENV, state_dir=tmp_path / "state", telemetry=NullTelemetry())
    submit(scaffold)
    scores = {
        "Quality": "2",
        "Clarity": "2",
        "Significance": "2",
        "Originality": "3",
        "Overall": "2",
        "Confidence": "5",
        "Recommendation": "Reject",
    }
    separator = "  " if formatting == "inline" else "\n\n"
    ratings = separator.join(f"**{name}:** {value}" for name, value in scores.items())
    if formatting == "table":
        ratings = "| Criterion | Rating |\n| --- | --- |\n" + "\n".join(
            f"| {name} | {value} |" for name, value in scores.items()
        )
    elif formatting == "bold_values":
        ratings = separator.join(f"**{name}:** **{value}**" for name, value in scores.items())
    feedback = separator.join(
        [
            # Longer than any real review (10.6k-14k characters); three must fit in the pinned review status.
            "**Summary:** " + "Full reviewer discussion. " * 600,
            "**Strengths:** (1) *Useful problem:* Context for the review.",
            "**Weaknesses:**",
            "1. *Confounded baselines:* Detailed reviewer evidence.",
            "2. **Missing ablation:** More detailed evidence.",
            "(3) *Binomial noise:* More detailed evidence.",
            ratings,
        ]
    )
    verdict = Verdict(passed=False, feedback=feedback, next_prompt=None)

    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return verdict

    scaffold.reviewer = SimpleNamespace(judge=judge)  # type: ignore[assignment]  # TODO(AE-399)
    gate = scaffold.loop.gates["research_review"]
    assert not asyncio.run(gate.check(gate_context(scaffold))).passed
    workspace = scaffold.context.workspace
    status = json.loads(workspace.read_file("REVIEW_STATUS.json"))
    assert status["verdict"]["passed"] is False and status["verdict"]["feedback"].count(feedback) == 3
    assert json.loads(workspace.read_file(status["review_path"]))["verdict"] == status["verdict"]
    workspace.write_file("PLAN.md", "Old plan. " * 10000)
    research = scaffold._research_context("pi")
    assert json.dumps(status, indent=2) in research
    assert "truncated" in research

    assert not asyncio.run(gate.check(gate_context(scaffold))).passed
    assert json.loads(workspace.read_file("REVIEW_STATUS.json")) == status
    (root / "prompts/review.md").write_text("Updated review rubric")
    verdict = Verdict(
        passed=True, feedback="Overall (1-6): 5\nRecommendation: Accept\n### Remaining limitation", next_prompt=None
    )
    assert asyncio.run(gate.check(gate_context(scaffold))).passed
    latest = json.loads(workspace.read_file("REVIEW_STATUS.json"))
    assert latest["review_path"] != status["review_path"]
    assert latest["verdict"]["passed"] and latest["verdict"]["feedback"].count(verdict.feedback) == 3

    scaffold.context.resources = scaffold.context.steering = None
    scaffold.strategy.options = scaffold.strategy.options.model_copy(  # type: ignore[attr-defined]  # TODO(AE-399)
        update={"trigger_tokens": 50000, "keep_recent_items": 1}
    )
    summary = ScriptedModel(say("The review was lost from this handoff."))
    history = [
        {"role": "user", "content": feedback * 10},
        {"role": "assistant", "content": "Old review received."},
        {"role": "user", "content": "Finalize"},
    ]
    selected = asyncio.run(
        scaffold.runtime._select_input(  # type: ignore[attr-defined]  # TODO(AE-399)
            CallModelData(
                model_data=ModelInputData(input=history, instructions=""),  # type: ignore[arg-type]  # TODO(AE-399)
                agent=Agent(name="pi", model=summary),
                context=None,
            )
        )
    )
    assert "compaction:pi" in scaffold.context.usage.by_source
    tail = selected.input[-1].get("content")
    assert isinstance(tail, str)
    assert json.dumps(latest, indent=2) in tail
    assert "Confounded baselines" not in str(selected.input)
    assert "<research_context>" not in str(history)


# docstr-coverage:excused `TODO(AE-397): document test_finalization_reserve_does_not_claim_acceptance.`
def test_finalization_reserve_does_not_claim_acceptance(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    ctx = scaffold.context
    ctx.usage.started_at = ctx.now() - timedelta(days=6, hours=8)
    assert scaffold.loop.reserve_reason(ctx)
    assert not ctx.budget.exhausted(ctx.usage, now=ctx.now())


# docstr-coverage:excused `TODO(AE-397): document test_reserve_interrupts_research_and_persists_final_phase.`
def test_reserve_interrupts_research_and_persists_final_phase(scaffold, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    monkeypatch.setattr(sys.modules["crux_drop_in.tabpfn_extensions"], "cleanup_pods", lambda env: {})
    calls = []

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run(prompt, *, workflow):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        calls.append(workflow)
        if workflow == "research":
            await asyncio.Event().wait()
        return AgentOutcome(final_output="Packaged", completed=True)

    # docstr-coverage:excused `TODO(AE-397): document check.`
    async def check(ctx):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return GateResult(gate="final_review", passed=True, feedback="Packaged")

    ctx = scaffold.context
    ctx.resources = None
    ctx.budget = ctx.budget.model_copy(update={"max_wall_seconds": 2})
    ctx.usage.started_at = ctx.now()
    scaffold.loop.options = scaffold.loop.options.model_copy(
        update={"reserve_wall_seconds": 1.95, "poll_seconds": 0.01}
    )
    scaffold.loop.gates["final_review"] = SimpleNamespace(check=check)
    outcome = asyncio.run(
        scaffold.loop.run(
            SimpleNamespace(run=run, reviewer=None),
            scaffold.drop_in,
            ctx,
            scaffold.state,
            scaffold.store,
        )
    )
    assert outcome.status == "completed"
    assert calls == ["research", "finalize"]
    assert scaffold.store.load().phase_index == 2
    assert json.loads(ctx.workspace.read_file("FINALIZATION_REASON.json")) == {"reason": "time reserve"}


@pytest.mark.parametrize(
    "resource,amount,expected", [("models", 13_500, "model spend reserve"), ("gpu", 900, "gpu reserve")]
)
# docstr-coverage:excused `TODO(AE-397): document test_reported_spend_enters_reserve.`
def test_reported_spend_enters_reserve(scaffold, resource, amount, expected):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    from crux_scaffold.resources import ResourceMetric, ResourceSnapshot

    ctx = scaffold.context
    ctx.usage.started_at = ctx.now()
    ctx.resources._snapshots[resource] = ResourceSnapshot(
        as_of=ctx.now(), metrics={"cost_usd": ResourceMetric(value=amount, unit="USD")}
    )
    assert scaffold.loop.reserve_reason(ctx) == expected


# docstr-coverage:excused `TODO(AE-397): document test_deadline_cancels_an_unlimited_inflight_turn_and_saves_state.`
def test_deadline_cancels_an_unlimited_inflight_turn_and_saves_state(scaffold, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    cancelled = []
    monkeypatch.setattr(sys.modules["crux_drop_in.tabpfn_extensions"], "cleanup_pods", lambda env: {})

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    ctx = scaffold.context
    ctx.resources = None
    ctx.budget = ctx.budget.model_copy(update={"max_wall_seconds": 0.05})
    ctx.usage.started_at = ctx.now()
    scaffold.state.phase_index = 1
    workflow = SimpleNamespace(run=run, reviewer=None)
    outcome = asyncio.run(scaffold.loop.run(workflow, scaffold.drop_in, ctx, scaffold.state, scaffold.store))
    assert outcome.status == "budget_exhausted"
    assert cancelled == [True]
    assert scaffold.store.load().iteration == 0


# docstr-coverage:excused `TODO(AE-397): document test_completed_run_stays_completed_after_deadline.`
def test_completed_run_stays_completed_after_deadline(scaffold, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    monkeypatch.setattr(sys.modules["crux_drop_in.tabpfn_extensions"], "cleanup_pods", lambda env: {})
    scaffold.context.usage.started_at = scaffold.context.now() - timedelta(days=8)
    scaffold.state.phase_index = 2
    outcome = asyncio.run(
        scaffold.loop.run(SimpleNamespace(), scaffold.drop_in, scaffold.context, scaffold.state, scaffold.store)
    )
    assert outcome.status == "completed"


# docstr-coverage:excused `TODO(AE-397): document test_cleanup_deletes_only_exact_run_owned_pods_and_checks_pagination.`
def test_cleanup_deletes_only_exact_run_owned_pods_and_checks_pagination(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    extension = sys.modules["crux_drop_in.tabpfn_extensions"]
    calls = []

    # docstr-coverage:excused `TODO(AE-397): document request.`
    def request(method, path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        calls.append((method, path))
        if method == "DELETE":
            return {}
        if "cursor=next" in path:
            return {
                "pods": [{"id": "ours", "env": {"CRUX_RUN_SLUG": "tabpfn-test"}}],
                "pagination": {"hasNextPage": False, "nextCursor": None},
            }
        return {
            "pods": [{"id": "other", "env": {"CRUX_RUN_SLUG": "other-run"}}],
            "pagination": {"hasNextPage": True, "nextCursor": "next"},
        }

    outcome = extension.cleanup_pods(ENV, request=request)
    assert outcome == {"terminated": ["ours"], "failed": [], "discovery_complete": True}
    assert [path for method, path in calls if method == "DELETE"] == ["pods/ours"]


# docstr-coverage:excused `TODO(AE-397): document test_final_gate_preserves_reject_and_requires_current_evidence.`
def test_final_gate_preserves_reject_and_requires_current_evidence(scaffold):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    digest = submit(scaffold)
    verdict = Verdict(passed=False, feedback="Overall (1-6): 2\nRecommendation: Reject", next_prompt=None)

    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge(*args, **kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        return verdict

    scaffold.reviewer = SimpleNamespace(judge=judge)
    gate = scaffold.loop.gates["final_review"]
    ctx = gate_context(scaffold, "finalize")
    assert not asyncio.run(gate.check(ctx)).passed
    workspace = scaffold.context.workspace
    status = json.loads(workspace.read_file("REVIEW_STATUS.json"))
    for path, text in {
        "README.md": "Run bash reproduce.sh",
        "reproduce.sh": "echo evidence",
        "results/index.html": "<html lang='en'><title>Results</title><h1>Results</h1></html>",
        "COMPLETION_REPORT.md": f"{digest}\n{status['review_path']}\nReject",
        "evidence/result.txt": "evidence",
    }.items():
        workspace.write_file(path, text)
    workspace.write_file(
        "evidence/claims.json",
        json.dumps(
            [
                {
                    "claim": "Test only",
                    "artifact": "evidence/result.txt",
                    "command": "cat evidence/result.txt",
                    "sha256": hashlib.sha256(b"evidence").hexdigest(),
                }
            ]
        ),
    )
    assert not asyncio.run(gate.check(ctx)).passed
    (scaffold.context.state_dir / "tabpfn/reserve.json").write_text('{"reason":"time reserve"}')
    workspace.write_file("reproduce.sh", "exit 1")
    assert not asyncio.run(gate.check(ctx)).passed
    workspace.write_file("reproduce.sh", "echo evidence")
    assert asyncio.run(gate.check(ctx)).passed
    assert json.loads(workspace.read_file("RUN_OUTCOME.json"))["accepted"] is False
    workspace.write_file("evidence/result.txt", "changed")
    assert not asyncio.run(gate.check(ctx)).passed


# docstr-coverage:excused `TODO(AE-397): document test_render_prompts_still_renders_the_drop_in.`
def test_render_prompts_still_renders_the_drop_in():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    spec = importlib.util.spec_from_file_location("tabpfn_render_prompts", EXAMPLE / "render_prompts.py")
    render_prompts = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]  # TODO(AE-399)
    spec.loader.exec_module(render_prompts)  # type: ignore[union-attr]  # TODO(AE-399)
    rendered = render_prompts.render()
    assert rendered.startswith("# TabPFN run: prompts")
    # A fenced template inside a prompt keeps its line breaks, and the file's block uses a longer fence around it.
    assert "\nResources\nTime <elapsed> h of <total> h" in rendered
    assert "````text\n" in rendered
    assert render_prompts.unwrap("a\nb\n```text\nc\nd\n```\ne\nf") == "a b\n```text\nc\nd\n```\ne f"
