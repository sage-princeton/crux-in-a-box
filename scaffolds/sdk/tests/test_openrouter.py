"""Exercise the actual SDK's Responses adapter against scripted HTTP, without model calls."""

import asyncio
import hashlib
import json
import tomllib
from collections import deque
from pathlib import Path

import httpx
import pytest
from agents import SQLiteSession
from openai import APIStatusError, AsyncOpenAI
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from crux_scaffold.cli import main
from crux_scaffold.context_strategies import estimate_tokens
from crux_scaffold.drop_in import DropInDirectory
from crux_scaffold.errors import InvalidDropInError
from crux_scaffold.openai_agents_sdk.openai_agents_runtime import probe_model
from crux_scaffold.openai_agents_sdk.runtime_config import RuntimeConfig
from crux_scaffold.telemetry import NullTelemetry, RunIdentity, telemetry_from_env

ENV = {"CRUX_MODEL": "google/gemini-4-argon", "CRUX_REASONING_EFFORT": "low", "OPENROUTER_API_KEY": "test-key"}
PROVIDER_CONFIG = """
[runtime]

[runtime.model_provider]
type = "openai-compatible"
api = "responses"
base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"

[runtime.model_provider.extra_body.provider]
only = ["google-vertex"]
allow_fallbacks = false
"""


# docstr-coverage:excused `TODO(AE-397): document response.`
def response(*output):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return {
        "id": "gen-test",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": ENV["CRUX_MODEL"],
        "output": list(output),
        "parallel_tool_calls": True,
        "tools": [],
        "tool_choice": "auto",
        "usage": {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 25},
            "output_tokens": 30,
            "output_tokens_details": {"reasoning_tokens": 20},
            "total_tokens": 130,
            "is_byok": True,
            "cost": 0,
        },
    }


# docstr-coverage:excused `TODO(AE-397): document say.`
def say(text):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return {
        "type": "message",
        "id": "msg-test",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


# docstr-coverage:excused `TODO(AE-397): document call.`
def call(name, arguments, id="call-test"):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    return {
        "type": "function_call",
        "id": id,
        "call_id": id,
        "name": name,
        "arguments": json.dumps(arguments),
        "status": "completed",
    }


@pytest.fixture
# docstr-coverage:excused `TODO(AE-397): document router.`
def router(monkeypatch, drop_in_dir):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write(PROVIDER_CONFIG)
    requests, pending, configs = [], deque(), []  # type: ignore[var-annotated]  # TODO(AE-399)

    # docstr-coverage:excused `TODO(AE-397): document handle.`
    def handle(request):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        assert request.url.path in {"/api/v1/responses", "/api/v1/chat/completions"}
        assert request.headers["authorization"] == "Bearer test-key"
        requests.append(json.loads(request.content))
        body = pending.popleft()
        status, body = body if isinstance(body, tuple) else (503 if "error" in body else 200, body)
        return httpx.Response(status, json=body)

    # docstr-coverage:excused `TODO(AE-397): document client.`
    def client(**kwargs):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        configs.append(kwargs)
        return AsyncOpenAI(
            **kwargs,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),  # type: ignore[arg-type]  # TODO(AE-399)
        )

    monkeypatch.setattr("crux_scaffold.openai_agents_sdk.model_connection.AsyncOpenAI", client)
    return requests, pending, configs


# docstr-coverage:excused `TODO(AE-397): document test_argon_tools_delegates_billing_and_session_state.`
def test_argon_tools_delegates_billing_and_session_state(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, configs = router
    reasoning = {
        "type": "reasoning",
        "id": "rs-test",
        "summary": [{"type": "summary_text", "text": "Check file"}],
        "encrypted_content": "signed-state",
    }
    pending.extend(
        [
            response(
                reasoning,
                call("write_file", {"path": "NOTE.md", "content": "hello"}),
                call("reviewer", {"brief": "Review NOTE.md"}, "review-call"),
                call("delegate_inbox", {"wait_seconds": 5}, "collect-call"),
            ),
            response(say("looks fine")),
            response(say("done")),
        ]
    )
    scaffold = assemble(drop_in_dir, env=ENV)
    assert asyncio.run(scaffold.run()).final_output == "done"
    assert (scaffold.drop_in.workspace / "NOTE.md").read_text() == "hello"
    assert len(configs) == 1 and configs[0]["api_key"] == "test-key"
    assert all(request["model"] == ENV["CRUX_MODEL"] and request["store"] is False for request in requests)
    assert all(request["provider"] == {"only": ["google-vertex"], "allow_fallbacks": False} for request in requests)
    assert all(request["reasoning"] == {"effort": "low", "summary": "auto"} for request in requests)
    assert all("reasoning.encrypted_content" in request["include"] for request in requests)
    assert requests[1]["instructions"].startswith("You are the reviewer.")
    assert "<resource_status>" in str(requests[1]["input"][-1])
    assert "Handle the request" not in str(requests[1]["input"])
    assert requests[0]["instructions"] == requests[2]["instructions"]
    assert requests[0]["input"][:-1] == requests[2]["input"][: len(requests[0]["input"]) - 1]
    assert all(request["input"][-1]["role"] == "user" for request in requests)
    assert all(str(request["input"]).count("<resource_status>") == 1 for request in requests)
    assert any(item.get("encrypted_content") == "signed-state" for item in requests[2]["input"])
    assert scaffold.context.usage.total_tokens == 390
    assert scaffold.context.usage.by_source["reviewer"].requests == 1
    assert scaffold.context.usage.by_source["pm"].cached_input_tokens == 50
    assert scaffold.context.usage.by_source["pm"].reasoning_output_tokens == 40


# docstr-coverage:excused `TODO(AE-397): document test_the_orchestrator_history_survives_a_restart.`
def test_the_orchestrator_history_survives_a_restart(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router

    # docstr-coverage:excused `TODO(AE-397): document turn.`
    async def turn(scaffold, prompt):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            return await scaffold.workflow.run(prompt, workflow="test")

    pending.extend(
        [
            response(
                {"type": "reasoning", "id": "rs-memory", "summary": [], "encrypted_content": "remembered-signature"},
                say("remember 42"),
            ),
            response(say("42")),
        ]
    )
    asyncio.run(turn(assemble(drop_in_dir, env=ENV), "remember"))
    asyncio.run(turn(assemble(drop_in_dir, env=ENV), "recall"))
    assert "remember 42" in str(requests[1]["input"])
    assert "remembered-signature" in str(requests[1]["input"])
    assert str(requests[1]["input"]).count("<resource_status>") == 1
    assert not requests[1].get("previous_response_id")


# docstr-coverage:excused `TODO(AE-397): document test_the_same_provider_settings_apply_to_the_probe.`
def test_the_same_provider_settings_apply_to_the_probe(router, drop_in_dir):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    pending.append(response(say("SCAFFOLD-PROBE")))
    options = RuntimeConfig.from_config(DropInDirectory.load(drop_in_dir).config.runtime)
    assert (
        asyncio.run(probe_model(ENV, "Say SCAFFOLD-PROBE", NullTelemetry(), model_provider=options.model_provider))
        == "SCAFFOLD-PROBE"
    )
    assert requests[0]["provider"]["only"] == ["google-vertex"] and requests[0]["store"] is False


@pytest.mark.parametrize("model", [ENV["CRUX_MODEL"], "anthropic/claude-fable-5.1"])
# docstr-coverage:excused `TODO(AE-397): document test_the_judge_uses_the_provider_and_accounts_for_usage_details.`
def test_the_judge_uses_the_provider_and_accounts_for_usage_details(router, drop_in_dir, assemble, model):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, configs = router
    pending.append(response(say(json.dumps({"passed": True, "feedback": "Checked.", "next_prompt": None}))))
    scaffold = assemble(drop_in_dir, env={**ENV, "CRUX_MODEL": model})

    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            return await scaffold.reviewer.judge("quality", "Check the evidence.", "Evidence.", tools=[], max_turns=1)

    assert asyncio.run(judge()).passed
    assert len(configs) == 1
    assert requests[0]["model"] == model
    assert "<resource_status>" not in str(requests[0])
    assert ("prompt_cache_breakpoint" in str(requests[0])) == model.startswith("anthropic/")
    assert requests[0]["provider"] == {"only": ["google-vertex"], "allow_fallbacks": False}
    usage = scaffold.context.usage.by_source["judge:quality"]
    assert usage.requests == 1 and usage.total_tokens == 130
    assert usage.cached_input_tokens == 25 and usage.reasoning_output_tokens == 20


# docstr-coverage:excused `TODO(AE-397): document test_preset_reaches_agents_judges_and_probe_without_request_overrides.`
def test_preset_reaches_agents_judges_and_probe_without_request_overrides(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    config = drop_in_dir / "scaffold.toml"
    config.write_text(config.read_text().split("[runtime.model_provider.extra_body.provider]")[0])
    model = "google/gemini-4-carbon@preset/ai-studio-priority"
    env = {**ENV, "CRUX_MODEL": model}
    pending.extend(
        [
            response(
                call("reviewer", {"brief": "Review the evidence."}, "review-call"),
                call("delegate_inbox", {"wait_seconds": 5}, "collect-call"),
            ),
            response(say("Checked.")),
            response(say("done")),
            response(say(json.dumps({"passed": True, "feedback": "Checked.", "next_prompt": None}))),
            response(say("SCAFFOLD-PROBE")),
        ]
    )
    scaffold = assemble(drop_in_dir, env=env)

    # docstr-coverage:excused `TODO(AE-397): document run.`
    async def run():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            await scaffold.workflow.run("Start.", workflow="test")
            verdict = await scaffold.reviewer.judge(
                "quality", "Check the evidence.", "Evidence.", tools=[], max_turns=1
            )
        assert (
            await probe_model(
                env, "Say SCAFFOLD-PROBE", NullTelemetry(), model_provider=scaffold.runtime.config.model_provider
            )
            == "SCAFFOLD-PROBE"
        )
        return verdict

    assert asyncio.run(run()).passed
    assert len(requests) == 5
    assert all(request["model"] == model for request in requests)
    assert all(
        not {"max_output_tokens", "max_tokens", "service_tier", "provider"} & request.keys() for request in requests
    )


@pytest.mark.parametrize("name", ["tabpfn-full", "contrastive-rl-full"])
# docstr-coverage:excused `TODO(AE-397): document test_carbon_drop_ins_use_the_preset_without_request_overrides.`
def test_carbon_drop_ins_use_the_preset_without_request_overrides(name):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    config = tomllib.loads((Path(__file__).resolve().parents[1] / "run-harness" / name / "scaffold.toml").read_text())
    provider = config["runtime"]["model_provider"]
    assert not {"max_output_tokens", "service_tier", "extra_body"} & provider.keys()
    for gate in ("research_review", "final_review"):
        assert config["gates"][gate]["models"] == [
            "google/gemini-4-carbon@preset/ai-studio-priority",
            "anthropic/claude-opus-5.5",
            "openai/gpt-6-astra",
        ]
    example = (Path(__file__).resolve().parents[1] / "run-harness" / name / "placeholders.txt.example").read_text()
    assert "\nOPENAI_AGENTS_MODEL=google/gemini-4-carbon@preset/ai-studio-priority\n" in example


@pytest.mark.parametrize(
    "run_model,judge_model",
    [
        (ENV["CRUX_MODEL"], "anthropic/claude-opus-5.5"),
        ("anthropic/claude-opus-5.5", ENV["CRUX_MODEL"]),
        ("anthropic/claude-opus-5.5", "google/gemini-4-carbon@preset/ai-studio-priority"),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_judge_cache_boundaries_follow_its_model_override.`
def test_judge_cache_boundaries_follow_its_model_override(router, drop_in_dir, assemble, run_model, judge_model):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    pending.extend(
        [
            response(call("read_file", {"path": "AGENTS.md"})),
            response(say('{"passed":true,"feedback":"Checked.","next_prompt":null}')),
        ]
    )
    scaffold = assemble(drop_in_dir, env={**ENV, "CRUX_MODEL": run_model})

    # docstr-coverage:excused `TODO(AE-397): document judge.`
    async def judge():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        async with scaffold.resources():
            return await scaffold.reviewer.judge(
                "quality", "Check the evidence.", "Evidence.", tools=["read_file"], max_turns=2, model=judge_model
            )

    assert asyncio.run(judge()).passed
    assert len(requests) == 2
    for request in requests:
        assert request["model"] == judge_model
        assert ("prompt_cache_breakpoint" in str(request)) == judge_model.startswith("anthropic/")
        assert "<resource_status>" not in str(request)
    if judge_model.startswith("anthropic/"):
        assert requests[0]["input"][0] == requests[1]["input"][0]
        assert requests[0]["input"][0]["content"][0]["prompt_cache_breakpoint"] == {"mode": "explicit"}
        assert requests[1]["input"][-1]["type"] == "function_call_output"
        assert requests[1]["input"][-1]["output"][0]["prompt_cache_breakpoint"] == {"mode": "explicit"}


# docstr-coverage:excused `TODO(AE-397): document test_missing_provider_credentials_fail_before_any_request.`
def test_missing_provider_credentials_fail_before_any_request(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, _, _ = router
    with pytest.raises(InvalidDropInError, match="OPENROUTER_API_KEY"):
        assemble(drop_in_dir, env={"CRUX_MODEL": "gemini-test"}).runtime.build()
    assert requests == []


@pytest.mark.parametrize(
    "old,new,error",
    [
        ('type = "openai-compatible"', "", "Field required"),
        ('api = "responses"', "", "Field required"),
        ('api = "responses"', 'api = "typo"', "responses"),
        ('type = "openai-compatible"', 'type = "typo"', "openai-compatible"),
        ('base_url = "https://openrouter.ai/api/v1"', "", "requires base_url"),
        ('api_key_env = "OPENROUTER_API_KEY"', 'api_key_env = "bad-name"', "String should match"),
        (
            "[runtime.model_provider.extra_body.provider]",
            '[runtime.model_provider.extra_body]\nmodel = "other"\n[runtime.model_provider.extra_body.provider]',
            "cannot override",
        ),
        (
            "[runtime.model_provider.extra_body.provider]",
            '[runtime.model_provider.extra_body]\nreasoning_effort = "high"\n[runtime.model_provider.extra_body.provider]',
            "cannot override",
        ),
        (
            'api_key_env = "OPENROUTER_API_KEY"',
            'api_key_env = "OPENROUTER_API_KEY"\nmax_output_tokens = 65536',
            "Extra inputs are not permitted",
        ),
        (
            'api_key_env = "OPENROUTER_API_KEY"',
            'api_key_env = "OPENROUTER_API_KEY"\nservice_tier = "priority"',
            "Extra inputs are not permitted",
        ),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_invalid_provider_settings_are_rejected.`
def test_invalid_provider_settings_are_rejected(router, drop_in_dir, assemble, old, new, error):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    path = drop_in_dir / "scaffold.toml"
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(InvalidDropInError, match=error):
        assemble(drop_in_dir, env=ENV)


# docstr-coverage:excused `TODO(AE-397): document test_a_vertex_only_route_never_falls_back.`
def test_a_vertex_only_route_never_falls_back(router, drop_in_dir, assemble, monkeypatch):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    # An API error is retried on the same Vertex-only route, never through a direct or alternate provider.
    monkeypatch.setattr("crux_scaffold.openai_agents_sdk.model_connection.MODEL_RETRIES", 1)
    monkeypatch.setattr("agents.run_internal.model_retry._sleep_for_retry", lambda delay: asyncio.sleep(0))
    pending.extend([{"error": {"message": "No eligible Vertex endpoint", "code": "provider_unavailable"}}] * 2)
    with pytest.raises(APIStatusError, match="No eligible Vertex endpoint"):
        asyncio.run(assemble(drop_in_dir, env=ENV).run())
    assert len(requests) == 2
    assert all(
        request["provider"]["only"] == ["google-vertex"] and request["provider"]["allow_fallbacks"] is False
        for request in requests
    )


@pytest.mark.parametrize("source", ["pi", "judge", "compaction"])
# docstr-coverage:excused `TODO(AE-397): document test_unrecoverable_http400_stops_without_retry_and_preserves_state.`
def test_unrecoverable_http400_stops_without_retry_and_preserves_state(router, drop_in_dir, tmp_path, capsys, source):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    config = drop_in_dir / "scaffold.toml"
    if source == "judge":
        config.write_text(
            config.read_text().replace(
                'continue_prompt = "prompts/continue.md"', 'continue_prompt = "prompts/continue.md"\ngates = ["review"]'
            )
            + '\n[gates.review]\ntype = "llm_judge"\nrubric = "PROMPT.md"\n'
        )
        pending.append(response(say("ready")))
    elif source == "compaction":
        config.write_text(config.read_text() + '\n[context]\ntype = "compaction"\ntrigger_tokens = 12000\n')
        state = tmp_path / "state"
        state.mkdir()
        session = SQLiteSession("pm", state / "sessions.sqlite")
        asyncio.run(
            session.add_items(
                [
                    {"role": "user", "content": "historical task " * 10000},
                    {"role": "assistant", "content": "Earlier work completed."},
                ]
            )
        )
    pending.append(
        (
            400,
            {
                "error": {
                    "message": "Provider returned error secret-test-value",
                    "code": 400,
                    "metadata": {
                        "raw": json.dumps(
                            {
                                "error": {
                                    "status": "INVALID_ARGUMENT",
                                    "message": "Please ensure that function response turn comes immediately "
                                    "after a function call turn.",
                                }
                            }
                        )
                    },
                }
            },
        )
    )
    state = tmp_path / "state"
    assert main(["run", "--drop-in", str(drop_in_dir), "--state-dir", str(state)], env=ENV) == 2
    assert len(requests) == (2 if source == "judge" else 1)
    stderr = capsys.readouterr().err
    assert "model request rejected" in stderr and "state preserved" in stderr
    assert "secret-test-value" not in stderr
    saved = json.loads((state / "state.json").read_text())
    assert saved["iteration"] == 0 and not saved["history"]
    assert bool(list(state.glob("pending-turn-*.json"))) == (source != "judge")


# docstr-coverage:excused `TODO(AE-397): document test_existing_pending_reset_recovers_without_history_edits_or_extra_model_calls.`
def test_existing_pending_reset_recovers_without_history_edits_or_extra_model_calls(router, drop_in_dir, tmp_path):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    config = drop_in_dir / "scaffold.toml"
    config.write_text(
        config.read_text().replace(
            'tools = ["read_file", "write_file", "rest"]',
            'tools = ["read_file", "write_file", "rest", "restart_context"]',
        )
        + '\n[context]\ntype = "compaction"\ntrigger_tokens = 12000\n'
    )
    prompt = DropInDirectory.load(drop_in_dir).prompt("PROMPT.md")
    history = [
        {"role": "user", "content": prompt},
        call("read_file", {"path": "AGENTS.md"}, "old"),
        {"type": "function_call_output", "call_id": "old", "output": "old direction"},
        {"type": "reasoning", "id": "rs-reset", "summary": [], "encrypted_content": "old-signature"},
        call("restart_context", {"handoff": "Continue with B."}, "reset"),
        {"type": "function_call_output", "call_id": "reset", "output": "Context restarted. Continue with B."},
    ]
    state = tmp_path / "state"
    state.mkdir()
    session = SQLiteSession("pm", state / "sessions.sqlite")
    asyncio.run(session.add_items(history))
    suffix = hashlib.sha256(b"pm").hexdigest()
    (state / f"pending-turn-{suffix}.json").write_text(
        json.dumps(
            {"workflow": "main", "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "history_items": 0}
        )
    )
    (state / f"compaction-{suffix}.json").write_text(
        json.dumps({"covered_items": 3, "prefix_sha256": "old-checkpoint", "summary": "old direction"})
    )
    pending.append(response(say("Resumed B.")))
    assert main(["run", "--drop-in", str(drop_in_dir), "--state-dir", str(state)], env=ENV) == 0
    assert len(requests) == 1 and requests[0]["input"][0]["role"] == "user"
    assert "Continue with B." in json.dumps(requests[0]["input"])
    assert "old direction" not in json.dumps(requests[0]["input"])
    assert "old-signature" not in json.dumps(requests[0]["input"])
    saved = asyncio.run(session.get_items())
    assert len(saved) == len(history) + 1
    assert saved[: len(history)] == history
    assert sum(item.get("content") == prompt for item in saved) == 1
    assert not list(state.glob("pending-turn-*.json"))


@pytest.mark.parametrize("reasoning_field", ["summary", "content", "encrypted_only"])
# docstr-coverage:excused `TODO(AE-397): document test_openrouter_generations_reach_langfuse_with_model_reasoning_and_usage.`
def test_openrouter_generations_reach_langfuse_with_model_reasoning_and_usage(  # type: ignore[no-untyped-def]  # TODO(AE-398)
    router,
    drop_in_dir,
    assemble,
    reasoning_field,
):
    _, pending, _ = router
    exporter = InMemorySpanExporter()
    env = {
        **ENV,
        "RUN_SLUG": "Google-Argon-Smoke-Test",
        "LANGFUSE_PUBLIC_KEY": f"pk-or-test-{reasoning_field}",
        "LANGFUSE_SECRET_KEY": "sk-or-test",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:9",
    }
    telemetry = telemetry_from_env(env, RunIdentity.from_env(env), span_exporter=exporter)
    reasoning = {"type": "reasoning", "id": "rs-test", "summary": [], "encrypted_content": "opaque-fixture"}
    if reasoning_field != "encrypted_only":
        reasoning[reasoning_field] = [
            {  # type: ignore[list-item]  # TODO(AE-399)
                "type": "summary_text" if reasoning_field == "summary" else "reasoning_text",
                "text": "Compared the alternatives",
            }
        ]
    pending.append(response(reasoning, say("done")))
    scaffold = assemble(drop_in_dir, env=env, telemetry=telemetry)
    asyncio.run(scaffold.run())
    spans = exporter.get_finished_spans()
    generations = [span for span in spans if span.attributes.get("openinference.span.kind") == "LLM"]  # type: ignore[union-attr]  # TODO(AE-399)
    assert generations and len({span.context.trace_id for span in spans}) == 1
    generation = generations[0]
    assert generation.attributes["llm.model_name"] == ENV["CRUX_MODEL"]  # type: ignore[index]  # TODO(AE-399)
    assert ("Compared the alternatives" in generation.attributes["output.value"]) == (  # type: ignore[index, operator]  # TODO(AE-399)
        reasoning_field != "encrypted_only"
    )
    assert generation.attributes["session.id"] == "Google-Argon-Smoke-Test"  # type: ignore[index]  # TODO(AE-399)
    assert generation.attributes["llm.token_count.prompt"] == 100  # type: ignore[index]  # TODO(AE-399)
    assert generation.attributes["llm.token_count.completion"] == 30  # type: ignore[index]  # TODO(AE-399)
    usage = scaffold.context.usage.by_source["pm"]
    assert (usage.total_tokens, usage.cached_input_tokens, usage.reasoning_output_tokens) == (130, 25, 20)


# docstr-coverage:excused `TODO(AE-397): document test_a_chat_completions_provider_uses_the_sdk_adapter.`
def test_a_chat_completions_provider_uses_the_sdk_adapter(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    path = drop_in_dir / "scaffold.toml"
    path.write_text(path.read_text().replace('api = "responses"', 'api = "chat-completions"'))
    requests, pending, _ = router
    pending.append(
        {
            "id": "chat-test",
            "object": "chat.completion",
            "created": 1,
            "model": ENV["CRUX_MODEL"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "done"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
        }
    )
    assert asyncio.run(assemble(drop_in_dir, env=ENV).run()).final_output == "done"
    assert requests[0]["messages"] and "input" not in requests[0]
    assert "include" not in requests[0] and requests[0]["reasoning_effort"] == "low"
    assert requests[0]["messages"][-1]["role"] == "user"
    assert "<resource_status>" in str(requests[0]["messages"][-1])


@pytest.mark.parametrize("api", ["responses", "chat-completions"])
@pytest.mark.parametrize("strategy", ["persistent", "trim_recent"])
# docstr-coverage:excused `TODO(AE-397): document test_claude_cache_boundaries_follow_retained_history_without_entering_the_session.`
def test_claude_cache_boundaries_follow_retained_history_without_entering_the_session(  # type: ignore[no-untyped-def]  # TODO(AE-398)
    router,
    drop_in_dir,
    assemble,
    api,
    strategy,
):
    path = drop_in_dir / "scaffold.toml"
    path.write_text(
        path.read_text().replace('api = "responses"', f'api = "{api}"')
        + f'\n[context]\ntype = "{strategy}"\n'
        + ("max_items = 3\n" if strategy == "trim_recent" else "")
    )
    requests, pending, _ = router
    env = {**ENV, "CRUX_MODEL": "anthropic/claude-fable-5.1@preset/vertex-only"}
    outputs = [
        call("write_file", {"path": "NOTE.md", "content": "one"}),
        call("write_file", {"path": "NOTE.md", "content": "two"}, "call-two"),
        say("done"),
        say("recalled"),
    ]
    for output in outputs:
        if api == "responses":
            pending.append(response(output))
        else:
            message = (
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": output["call_id"],
                            "type": "function",
                            "function": {"name": output["name"], "arguments": output["arguments"]},
                        }
                    ],
                }
                if output["type"] == "function_call"
                else {"role": "assistant", "content": output["content"][0]["text"]}
            )
            pending.append(
                {
                    "id": "chat-test",
                    "object": "chat.completion",
                    "created": 1,
                    "model": env["CRUX_MODEL"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                            "message": message,
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
                }
            )

    exporter = InMemorySpanExporter()
    env.update(
        RUN_SLUG="Context-Wire-Test",
        LANGFUSE_PUBLIC_KEY=f"pk-context-{api}-{strategy}",
        LANGFUSE_SECRET_KEY="sk-context-test",
        LANGFUSE_BASE_URL="http://127.0.0.1:9",
    )
    telemetry = telemetry_from_env(env, RunIdentity.from_env(env), span_exporter=exporter)

    # docstr-coverage:excused `TODO(AE-397): document turn.`
    async def turn(prompt):  # type: ignore[no-untyped-def]  # TODO(AE-398)
        scaffold = assemble(drop_in_dir, env=env, telemetry=telemetry)
        async with scaffold.resources():
            with telemetry.trace("wire-context"):
                await scaffold.workflow.run(prompt, workflow="test")
            telemetry.flush()
            return await scaffold.runtime.session.get_items()

    stored = asyncio.run(turn("Make the changes."))
    stored = asyncio.run(turn("Recall the changes."))
    assert "prompt_cache_breakpoint" not in str(stored)
    assert "<resource_status>" not in str(stored)
    snapshots = [item for item in stored if item.get("role") == "developer"]
    assert snapshots == []
    wire = [request["input" if api == "responses" else "messages"] for request in requests]
    for index, items in enumerate(wire):
        marked = [item for item in items if "prompt_cache_breakpoint" in str(item)]
        assert len(marked) == (2 if 0 < index < 3 or index == 3 and strategy == "persistent" else 1)
        assert marked[0] == items[0]
        assert items[0]["role"] == "developer"
        assert "PM standing context." in str(items[0])
        assert str(items).count("PM standing context.") == 1
        assert requests[index].get("instructions") is None
        assert items[0] == wire[0][0]
        assert "# CRUX standing context" not in str(items)
        assert "<resource_status>" not in str(marked)
        assert str(items).count("<resource_status>") == 1
    for items in wire[1:3]:
        last = next(item for item in reversed(items) if "prompt_cache_breakpoint" in str(item))
        assert last.get("type") == "function_call_output" if api == "responses" else last["role"] == "tool"

    generations = [
        span
        for span in exporter.get_finished_spans()
        if span.attributes.get("openinference.span.kind") == "LLM"  # type: ignore[union-attr]  # TODO(AE-399)
    ]
    assert len(generations) == len(requests)
    for span, request in zip(generations, requests, strict=True):
        assert not any(key.startswith("langfuse.observation.") for key in span.attributes)  # type: ignore[union-attr]  # TODO(AE-399)
        native = json.loads(span.attributes["input.value"])  # type: ignore[arg-type, index]  # TODO(AE-399)
        assert native == request["input" if api == "responses" else "messages"]
        assert request["tools"]
        assert json.loads(span.attributes["output.value"])  # type: ignore[arg-type, index]  # TODO(AE-399)
        assert len(span.attributes) < 128  # type: ignore[arg-type]  # TODO(AE-399)


@pytest.mark.parametrize(
    "model,host",
    [
        ("google/gemini-4-argon", "https://openrouter.ai/api/v1"),
        ("openai/gpt-5.4-mini", "https://openrouter.ai/api/v1"),
        ("anthropic/claude-fable-5.1", "https://another-provider.example/api/v1"),
    ],
)
# docstr-coverage:excused `TODO(AE-397): document test_claude_cache_markers_do_not_reach_other_models_or_gateways.`
def test_claude_cache_markers_do_not_reach_other_models_or_gateways(router, drop_in_dir, assemble, model, host):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    path = drop_in_dir / "scaffold.toml"
    path.write_text(path.read_text().replace("https://openrouter.ai/api/v1", host))
    requests, pending, _ = router
    pending.append(response(say("done")))
    asyncio.run(assemble(drop_in_dir, env={**ENV, "CRUX_MODEL": model}).run())
    assert "prompt_cache_breakpoint" not in str(requests)


# docstr-coverage:excused `TODO(AE-397): document test_explicit_extension_breakpoints_take_precedence.`
def test_explicit_extension_breakpoints_take_precedence(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    requests, pending, _ = router
    pending.append(response(say("done")))
    scaffold = assemble(drop_in_dir, env={**ENV, "CRUX_MODEL": "anthropic/claude-fable-5.1"})
    scaffold.strategy.select = lambda history: [
        {
            "role": "developer",
            "content": [
                {"type": "input_text", "text": str(index), "prompt_cache_breakpoint": {"mode": "explicit"}}
                for index in range(4)
            ],
        }
    ]
    asyncio.run(scaffold.run())
    assert str(requests[0]).count("prompt_cache_breakpoint") == 4


@pytest.mark.parametrize("api", ["responses", "chat-completions"])
@pytest.mark.parametrize("model", [ENV["CRUX_MODEL"], "anthropic/claude-fable-5.1"])
def test_compaction_uses_ordinary_inference_and_preserves_cache_boundaries(  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107  # TODO(AE-397, AE-398)
    router,
    drop_in_dir,
    assemble,
    api,
    model,
):
    """Verify compaction uses ordinary inference and preserves cache boundaries.

    :param router: Scripted HTTP provider fixture.
    :param drop_in_dir: Minimal temporary drop-in.
    :param assemble: Scaffold assembly fixture.
    :param api: Provider API adapter under test.
    :param model: Provider model identifier.
    """
    path = drop_in_dir / "scaffold.toml"
    path.write_text(
        path.read_text().replace('api = "responses"', f'api = "{api}"')
        + '\n[context]\ntype = "compaction"\ntrigger_tokens = 10000\nkeep_recent_items = 2\n'
    )
    (drop_in_dir / "workspace/bulk.txt").write_text("evidence " * 2200)
    requests, pending, _ = router
    for output in [
        call("read_file", {"path": "bulk.txt"}, "first"),
        call("read_file", {"path": "bulk.txt"}, "second"),
        say("Keep the task and conclusions."),
        say("done " * 4000),
        say("Updated handoff."),
        say("recalled"),
    ]:
        if api == "responses":
            pending.append(response(output))
        else:
            message = (
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": output["call_id"],
                            "type": "function",
                            "function": {"name": output["name"], "arguments": output["arguments"]},
                        }
                    ],
                }
                if output["type"] == "function_call"
                else {"role": "assistant", "content": output["content"][0]["text"]}
            )
            pending.append(
                {
                    "id": "chat-test",
                    "object": "chat.completion",
                    "created": 1,
                    "model": ENV["CRUX_MODEL"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                            "message": message,
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
                }
            )
    exporter = InMemorySpanExporter()
    env = {
        **ENV,
        "CRUX_MODEL": model,
        "RUN_SLUG": "Compaction-Wire-Test",
        "LANGFUSE_PUBLIC_KEY": f"pk-compaction-{api}-{model}",
        "LANGFUSE_SECRET_KEY": "sk-test",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:9",
    }
    telemetry = telemetry_from_env(env, RunIdentity.from_env(env), span_exporter=exporter)

    async def run(prompt):  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107, DOC201  # TODO(AE-397, AE-398)
        """Exercise the test conversation and inspect durable state.

        :param prompt: User task for the test turn.
        """
        scaffold = assemble(drop_in_dir, env=env, telemetry=telemetry)
        async with scaffold.resources():
            with telemetry.trace("compaction-wire"):
                await scaffold.workflow.run(prompt, workflow="main")
            return scaffold, await scaffold.runtime.session.get_items()

    scaffold, stored = asyncio.run(run("Read twice"))
    assert len(stored) == 6
    assert "Keep the task" not in str(stored) and "<resource_status>" not in str(stored)
    assert scaffold.context.usage.by_source["compaction:pm"].total_tokens == 130
    scaffold, stored = asyncio.run(run("Recall"))
    assert len(stored) == 8 and "Updated handoff" not in str(stored)
    telemetry.flush()
    wire = [request["input" if api == "responses" else "messages"] for request in requests]
    assert all(request["model"] == model for request in requests)
    assert all(request["provider"] == {"only": ["google-vertex"], "allow_fallbacks": False} for request in requests)
    for index in (2, 4):
        assert "CONTEXT CHECKPOINT COMPACTION" in str(wire[index][-1])
        assert "<resource_status>" not in str(wire[index])
        assert not requests[index].get("tools")
        assert not requests[index].get("previous_response_id")
        assert requests[index].get("reasoning_effort", requests[index].get("reasoning", {}).get("effort")) == "low"
    assert "Keep the task" in str(wire[3]) and "first" not in str(wire[3])
    assert "Updated handoff" in str(wire[5])
    assert "prompt_cache_breakpoint" not in str(stored)
    if model.startswith("anthropic/"):
        assert all(items[0] == wire[0][0] for items in wire)
        assert all("prompt_cache_breakpoint" in str(items[0]) for items in wire)
        for index in (3, 5):
            marked = [item for item in wire[index] if "prompt_cache_breakpoint" in str(item)]
            assert len(marked) == 2
            assert "<resource_status>" not in str(marked)
            assert "prompt_cache_breakpoint" not in str(wire[index][-1])
    else:
        if api == "responses":
            assert all(request["instructions"] == requests[0]["instructions"] for request in requests)
        else:
            assert all(messages[0] == wire[0][0] for messages in wire)
        assert "prompt_cache_breakpoint" not in str(requests)
    spans = exporter.get_finished_spans()
    assert len([span for span in spans if span.name == "compaction:pm"]) == 2
    assert len([span for span in spans if span.attributes.get("openinference.span.kind") == "LLM"]) == 4  # type: ignore[union-attr]  # TODO(AE-399)


def test_compaction_fits_the_rendered_request_after_a_large_tool_result(router, drop_in_dir, assemble):  # type: ignore[no-untyped-def]  # noqa: DOC106, DOC107  # TODO(AE-397, AE-398)
    """Compact through the latest tool batch and check what actually reaches the adapter.

    :param router: Scripted HTTP provider fixture.
    :param drop_in_dir: Minimal temporary drop-in.
    :param assemble: Scaffold assembly fixture.
    """
    with (drop_in_dir / "scaffold.toml").open("a") as config:
        config.write('\n[context]\ntype = "compaction"\ntrigger_tokens = 6000\nkeep_recent_items = 20\n')
    (drop_in_dir / "workspace" / "large.txt").write_text("evidence " * 10000)
    requests, pending, _ = router
    pending.extend(
        [
            response(call("read_file", {"path": "large.txt"})),
            response(say("Evidence reviewed. Finish.")),
            response(say("done")),
            response(say("recalled")),
        ]
    )
    scaffold = assemble(drop_in_dir, env=ENV)

    async def run():  # type: ignore[no-untyped-def]  # noqa: DOC202  # TODO(AE-397, AE-398)
        """Continue after compaction and inspect the unchanged durable tool result.

        :returns: None; assertions check both inference and storage.
        """
        async with scaffold.resources():
            await scaffold.workflow.run("Read large.txt, then finish.", workflow="main")
            await scaffold.workflow.run("Recall the findings.", workflow="main")
            stored = await scaffold.runtime.session.get_items()
            assert any(item.get("type") == "function_call_output" and len(item["output"]) >= 20000 for item in stored)

    asyncio.run(run())
    assert len(requests) == 4
    assert "CONTEXT CHECKPOINT COMPACTION" in str(requests[1]["input"][-1])
    assert not requests[1].get("tools")
    for request in (requests[2], requests[3]):
        assert "Evidence reviewed." in str(request["input"])
        assert "<resource_status>" in str(request["input"][-1])
        assert estimate_tokens([request.get("instructions"), request["input"], request["tools"]]) < 6000
    assert scaffold.context.usage.by_source["compaction:pm"].requests == 1
