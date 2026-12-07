"""Verify the scanner router against mocked OpenRouter traffic."""

import json
from typing import cast
from unittest.mock import Mock

import pytest
import requests  # type: ignore[import, import-untyped]
from analysis.pipeline import scanner_router
from analysis.pipeline.scan_catalog_config import EVENT_SCHEMA
from analysis.pipeline.scanner_results import EVENT_FORMAT, SCHEMA
from analysis.pipeline.scanner_router import (
    NEON,
    SOL,
    SONNET,
    OpenRouter,
    RouterError,
    batch_parts,
    request_body,
    transport_for,
)


@pytest.fixture
def router() -> tuple[OpenRouter, Mock]:
    """Provide an adapter that cannot issue a real request.

    :returns: Adapter and mocked request function.
    """
    session = Mock(spec=requests.Session)
    return OpenRouter("fixture-key", session=session), session.request


@pytest.mark.parametrize(
    ("model", "provider"),
    [(SONNET, "Anthropic"), (SOL, "OpenAI"), (NEON, "Google")],
)
def test_sync_body_preserves_text_and_pins_provider(model: str, provider: str) -> None:
    """All routes use the same literal inputs and strict result schema.

    :param model: Expected OpenRouter model slug.
    :param provider: Expected provider name.
    """
    body = request_body(model, " Logs…\n", " Question? ", batch=False)
    assert body["messages"][0]["content"][0]["text"] == " Logs…\n"
    assert body["messages"][1]["content"] == " Question? "
    assert body["model"] == model
    assert body["provider"] == {"only": [provider], "allow_fallbacks": False, "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True and schema["schema"] == SCHEMA
    assert body["max_tokens"] == 12_000
    assert transport_for(model) == "batch"


def test_cache_metadata_is_per_route() -> None:
    """Keep Sonnet's marker in both transports and Sol's breakpoint only in sync."""
    sol = request_body(SOL, "window", "one", batch=False)
    assert sol["prompt_cache_key"] == request_body(SOL, "window", "two", batch=False)["prompt_cache_key"]
    assert sol["prompt_cache_key"] != request_body(SOL, "different", "one", batch=False)["prompt_cache_key"]
    assert sol["prompt_cache_options"] == {"mode": "explicit"}
    assert sol["messages"][0]["content"][0]["prompt_cache_breakpoint"] == {"mode": "explicit"}
    for batch in (True, False):
        sonnet = request_body(SONNET, "window", "one", batch=batch)
        assert sonnet["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
        if batch:
            assert "model" not in sonnet and "provider" not in sonnet
    for model, batch in ((SOL, True), (NEON, True), (NEON, False)):
        body = request_body(model, "window", "one", batch=batch)
        assert body["messages"][0]["content"][0] == {"type": "text", "text": "window"}
        assert "prompt_cache_key" not in body and "prompt_cache_options" not in body
        if batch:
            assert "model" not in body and "provider" not in body


def test_complete_posts_pinned_body_without_redirects(router: tuple[OpenRouter, Mock]) -> None:
    """Return the raw completion envelope after one bounded request.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    completion = {"choices": [{"message": {"content": '{"findings": []}'}}], "usage": {"completion_tokens": 3}}
    send.return_value = Mock(status_code=200, **{"json.return_value": completion})
    body = request_body(SONNET, "window", "question", batch=False)
    assert client.complete(body) == completion
    send.assert_called_once_with(
        "POST",
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": "Bearer fixture-key", "Accept": "application/json"},
        json=body,
        timeout=(10, 300),
        allow_redirects=False,
    )


def test_complete_preserves_usage_on_decoded_error(router: tuple[OpenRouter, Mock]) -> None:
    """Keep usage available to the caller even if the completion has no choices.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    completion = {"error": {"message": "Provider failed to finish"}, "usage": {"cost": 0.01}}
    send.return_value = Mock(status_code=200, **{"json.return_value": completion})
    assert client.complete(request_body(SONNET, "window", "question", batch=False)) == completion


def test_router_accepts_only_pinned_event_schema(router: tuple[OpenRouter, Mock]) -> None:
    """Accept the catalog schema, but reject schema edits before network dispatch.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    send.return_value = Mock(status_code=200, **{"json.return_value": {"choices": []}})
    body = request_body(SONNET, "window", "question", batch=False, result_format=EVENT_FORMAT)
    assert body["response_format"]["json_schema"]["schema"] == EVENT_SCHEMA
    assert client.complete(body) == {"choices": []}
    body["response_format"]["json_schema"]["schema"]["additionalProperties"] = True
    with pytest.raises(ValueError, match="pinned configuration"):
        client.complete(body)
    send.assert_called_once()


@pytest.mark.parametrize(("model", "provider"), [(SONNET, "Anthropic"), (SOL, "OpenAI"), (NEON, "Google")])
def test_submit_and_poll_use_batch_envelope(router: tuple[OpenRouter, Mock], model: str, provider: str) -> None:
    """Keep item IDs and results intact across POST and GET.

    :param router: Router and mocked HTTP request method.
    :param model: Expected OpenRouter model slug.
    :param provider: Expected provider name.
    """
    client, send = router
    snapshot = {"id": "batch-fixture", "status": "completed", "results": [{"custom_id": "work_1"}]}
    send.side_effect = [
        Mock(status_code=202, **{"json.return_value": {"id": "batch-fixture", "status": "validating"}}),
        Mock(status_code=200, **{"json.return_value": snapshot}),
    ]
    item = {"custom_id": "work_1", "body": request_body(model, "café 🌱\n", "question", batch=True)}
    assert client.poll(client.submit(model, iter([item]))) == snapshot
    post, get = send.call_args_list
    assert post.args == ("POST", "https://openrouter.ai/api/v1/batches")
    envelope = {
        "endpoint": "/v1/chat/completions",
        "model": model,
        "provider": {"only": [provider], "allow_fallbacks": False},
        "completion_window": "24h",
        "requests": [item],
    }
    assert post.kwargs["headers"]["Content-Type"] == "application/json"
    assert "json" not in post.kwargs
    assert post.kwargs["data"] == json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()
    prepared = requests.Request(
        "POST", post.args[1], headers=post.kwargs["headers"], data=post.kwargs["data"]
    ).prepare()
    assert prepared.body == post.kwargs["data"]
    assert prepared.headers["Content-Length"] == str(len(post.kwargs["data"]))
    assert get.args == ("GET", "https://openrouter.ai/api/v1/batches/batch-fixture")


def test_never_sends_overrides_or_invalid_batch_ids(router: tuple[OpenRouter, Mock]) -> None:
    """Reject mutable routing overrides, duplicate IDs, and URL path escapes.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    body = request_body(SONNET, "window", "question", batch=False)
    body["provider"]["allow_fallbacks"] = True
    with pytest.raises(ValueError, match="pinned configuration"):
        client.complete(body)
    item = {"custom_id": "work_1", "body": request_body(SOL, "window", "question", batch=True)}
    with pytest.raises(ValueError, match="duplicate"):
        client.submit(SOL, [item, item])
    with pytest.raises(ValueError, match="pinned configuration"):
        client.submit(SONNET, [item])
    item["body"]["provider"] = {"only": ["OpenAI"], "require_parameters": True}
    with pytest.raises(ValueError, match="pinned configuration"):
        client.submit(SOL, [item])
    with pytest.raises(ValueError, match="Invalid OpenRouter batch ID"):
        client.poll("../other")
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        transport_for("openrouter/auto")
    send.assert_not_called()


def test_batch_parts_enforce_exact_wire_size(router: tuple[OpenRouter, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    """Count envelope overhead, UTF-8, escapes, and separators against the byte boundary.

    :param router: Router and mocked HTTP request method.
    :param monkeypatch: Overrides the size limit without allocating large buffers.
    """
    client, send = router
    send.return_value = Mock(status_code=202, **{"json.return_value": {"id": "batch-fixture"}})
    body = request_body(SONNET, '🌱\n"\\', "question", batch=True, result_format=EVENT_FORMAT)
    items = [("a", body), ("b", body)]
    payloads = [{"custom_id": key, "body": item} for key, item in items]
    client.submit(SONNET, payloads)
    size = len(send.call_args.kwargs["data"])
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", size + 1)
    assert list(batch_parts(SONNET, iter(items))) == [items]
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", size)
    assert list(batch_parts(SONNET, iter(items))) == [[items[0]], [items[1]]]
    with pytest.raises(ValueError, match="encoded size"):
        client.submit(SONNET, payloads)
    send.assert_called_once()


def test_batch_parts_preflight_before_yielding(
    router: tuple[OpenRouter, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An oversized final singleton rejects even when a full batch comes before it.

    :param router: Router and mocked HTTP request method.
    :param monkeypatch: Supplies a small test byte budget.
    """
    client, send = router
    base = request_body(NEON, "window", "question", batch=True)
    too_big = request_body(NEON, "🌱" * 3000, "question", batch=True)
    items = [(f"id-{index}", base) for index in range(40)] + [("too-big", too_big)]
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", 10_000)
    with pytest.raises(ValueError, match="encoded size"):
        for part in batch_parts(NEON, iter(items)):
            client.submit(NEON, [{"custom_id": key, "body": body} for key, body in part])
    send.assert_not_called()


def test_batch_parts_enforce_native_item_count(router: tuple[OpenRouter, Mock]) -> None:
    """Split at 40 items, reject a direct 41-item POST, and reject global duplicate IDs.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    body = request_body(SOL, "window", "question", batch=True)
    items = [(f"id-{index}", body) for index in range(41)]
    assert list(batch_parts(SOL, iter(items))) == [items[:40], items[40:]]
    assert list(batch_parts(SOL, [])) == []
    with pytest.raises(ValueError, match="item count"):
        client.submit(SOL, [{"custom_id": key, "body": value} for key, value in items])
    with pytest.raises(ValueError, match="duplicate"):
        next(batch_parts(SOL, [*items, items[0]]))
    send.assert_not_called()


@pytest.mark.parametrize("status", [302, 409, 422, 503])
def test_submit_http_errors_hide_gateway_body_and_mark_ambiguity(router: tuple[OpenRouter, Mock], status: int) -> None:
    """Surface HTTP status without exposing any response text or retrying submission.

    :param router: Router and mocked HTTP request method.
    :param status: Mocked HTTP status code.
    """
    client, send = router
    response = Mock(status_code=status, text="private log excerpt")
    send.return_value = response
    item = {"custom_id": "work_1", "body": request_body(SOL, "window", "question", batch=True)}
    with pytest.raises(RouterError, match=f"HTTP {status}") as caught:
        client.submit(SOL, [item])
    error = cast(RouterError, caught.value)
    assert error.status_code == status
    assert error.possibly_submitted == (status != 422)
    assert "private log excerpt" not in str(error)
    response.json.assert_not_called()
    assert send.call_count == 1


@pytest.mark.parametrize("batch", [True, False])
def test_post_timeout_is_ambiguous_without_exposing_transport_details(
    router: tuple[OpenRouter, Mock], batch: bool
) -> None:
    """Flag that the provider might have received a POST despite the timeout.

    :param router: Router and mocked HTTP request method.
    :param batch: Whether to send a batch or sync request.
    """
    client, send = router
    send.side_effect = requests.Timeout("private log excerpt")
    body = request_body(SOL, "window", "question", batch=batch)
    with pytest.raises(RouterError, match="transport failed") as caught:
        if batch:
            client.submit(SOL, [{"custom_id": "work_1", "body": body}])
        else:
            client.complete(body)
    error = cast(RouterError, caught.value)
    assert error.possibly_submitted
    assert error.__suppress_context__
    assert "private log excerpt" not in str(error)
    assert send.call_count == 1


def test_submit_without_batch_id_is_ambiguous(router: tuple[OpenRouter, Mock]) -> None:
    """An accepted submission with no usable ID still needs reconciliation.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    send.return_value = Mock(status_code=202, **{"json.return_value": {"status": "validating"}})
    item = {"custom_id": "work_1", "body": request_body(NEON, "window", "question", batch=True)}
    with pytest.raises(RouterError, match="did not return a valid batch ID") as caught:
        client.submit(NEON, [item])
    error = cast(RouterError, caught.value)
    assert error.possibly_submitted
    assert send.call_count == 1
