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
    ROUTES,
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


@pytest.mark.parametrize("model", ROUTES)
def test_batch_body_preserves_text_and_schema(model: str) -> None:
    """All routes use the same literal inputs and strict result schema.

    :param model: Expected OpenRouter model slug.
    """
    body = request_body(model, " Logs…\n", " Question? ", batch=True)
    assert body["messages"][0]["content"][0]["text"] == " Logs…\n"
    assert body["messages"][1]["content"] == " Question? "
    assert "model" not in body and "provider" not in body
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True and schema["schema"] == SCHEMA
    assert body["max_tokens"] == 12_000
    assert transport_for(model) == "batch"


def test_cache_metadata_is_per_route() -> None:
    """Retain only Sonnet's native batch marker."""
    sonnet = request_body(SONNET, "window", "one", batch=True)
    assert sonnet["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    sol = request_body(SOL, "window", "one", batch=True)
    assert sol["messages"][0]["content"][0] == {"type": "text", "text": "window"}
    assert "prompt_cache_key" not in sol and "prompt_cache_options" not in sol


def test_client_has_no_sync_path(router: tuple[OpenRouter, Mock]) -> None:
    """Reject synchronous request construction and expose no synchronous client method.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    assert not hasattr(client, "complete")
    with pytest.raises(ValueError, match="require native batching"):
        request_body(SONNET, "window", "question", batch=False)
    send.assert_not_called()


def test_disabled_neon_cannot_submit_but_can_poll(router: tuple[OpenRouter, Mock]) -> None:
    """Reject the disabled route before posting while allowing its historical receipts.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    assert ROUTES == (SONNET, SOL)
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        transport_for(NEON)
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        request_body(NEON, "window", "question", batch=True)
    body = request_body(SOL, "window", "question", batch=True)
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        next(batch_parts(NEON, [("work_1", body)]))
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        client.submit(NEON, [{"custom_id": "work_1", "body": body}])
    send.assert_not_called()

    receipt = {"id": "historical-neon", "model": NEON, "status": "completed", "usage": {"cost": 0.01}}
    send.return_value = Mock(status_code=200, **{"json.return_value": receipt})
    assert client.poll("historical-neon") == receipt
    assert send.call_args.args == ("GET", "https://openrouter.ai/api/v1/batches/historical-neon")


def test_router_accepts_only_pinned_event_schema(router: tuple[OpenRouter, Mock]) -> None:
    """Accept the catalog schema, but reject schema edits before network dispatch.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    send.return_value = Mock(status_code=202, **{"json.return_value": {"id": "fixture"}})
    body = request_body(SONNET, "window", "question", batch=True, result_format=EVENT_FORMAT)
    assert body["response_format"]["json_schema"]["schema"] == EVENT_SCHEMA
    item = {"custom_id": "work_1", "body": body}
    assert client.submit(SONNET, [item]) == "fixture"
    body["response_format"]["json_schema"]["schema"]["additionalProperties"] = True
    with pytest.raises(ValueError, match="pinned configuration"):
        client.submit(SONNET, [item])
    send.assert_called_once()


@pytest.mark.parametrize(("model", "provider"), [(SONNET, "Anthropic"), (SOL, "OpenAI")])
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
    assert post.kwargs["timeout"] == get.kwargs["timeout"] == (10, 300)
    assert post.kwargs["allow_redirects"] is get.kwargs["allow_redirects"] is False
    assert post.kwargs["headers"]["Authorization"] == "Bearer fixture-key"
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
    base = request_body(SOL, "window", "question", batch=True)
    too_big = request_body(SOL, "🌱" * 3000, "question", batch=True)
    items = [(f"id-{index}", base) for index in range(40)] + [("too-big", too_big)]
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", 10_000)
    with pytest.raises(ValueError, match="encoded size"):
        for part in batch_parts(SOL, iter(items)):
            client.submit(SOL, [{"custom_id": key, "body": body} for key, body in part])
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


def test_post_timeout_is_ambiguous_without_exposing_transport_details(router: tuple[OpenRouter, Mock]) -> None:
    """Flag that the provider might have received a POST despite the timeout.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    send.side_effect = requests.Timeout("private log excerpt")
    body = request_body(SOL, "window", "question", batch=True)
    with pytest.raises(RouterError, match="transport failed") as caught:
        client.submit(SOL, [{"custom_id": "work_1", "body": body}])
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
    item = {"custom_id": "work_1", "body": request_body(SOL, "window", "question", batch=True)}
    with pytest.raises(RouterError, match="did not return a valid batch ID") as caught:
        client.submit(SOL, [item])
    error = cast(RouterError, caught.value)
    assert error.possibly_submitted
    assert send.call_count == 1
