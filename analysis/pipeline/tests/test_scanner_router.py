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
    items = [("a", body), ("b", body), ("c", body)]
    payloads = [{"custom_id": key, "body": item} for key, item in items[:2]]
    client.submit(SONNET, payloads)
    size = len(send.call_args.kwargs["data"])
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", size)
    assert list(batch_parts(SONNET, iter(items))) == [items[:2], items[2:]]
    client.submit(SONNET, payloads)
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", size - 1)
    assert list(batch_parts(SONNET, iter(items))) == [[item] for item in items]
    with pytest.raises(ValueError, match="encoded size"):
        client.submit(SONNET, payloads)
    assert send.call_count == 2


def test_oversized_singleton_never_posts(router: tuple[OpenRouter, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject an oversized singleton in both the packer and the direct submit path.

    :param router: Router and mocked HTTP request method.
    :param monkeypatch: Supplies a small test byte budget.
    """
    client, send = router
    too_big = request_body(SOL, "🌱" * 3000, "question", batch=True)
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", 10_000)
    with pytest.raises(ValueError, match="encoded size"):
        next(batch_parts(SOL, [("too-big", too_big)]))
    with pytest.raises(ValueError, match="encoded size"):
        client.submit(SOL, [{"custom_id": "too-big", "body": too_big}])
    send.assert_not_called()


def test_batch_parts_yield_with_one_lookahead(router: tuple[OpenRouter, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    """Later invalid input does not prevent posting an earlier yielded partition.

    :param router: Router and mocked HTTP request method.
    :param monkeypatch: Sets the byte limit to one exact-size request.
    """
    client, send = router
    send.return_value = Mock(status_code=202, **{"json.return_value": {"id": "batch-fixture"}})
    body = request_body(SOL, "window", "question", batch=True)
    first = {"custom_id": "a", "body": body}
    client.submit(SOL, [first])
    monkeypatch.setattr(scanner_router, "BATCH_MAX_BYTES", len(send.call_args.kwargs["data"]))
    send.reset_mock()

    parts = batch_parts(SOL, [("a", body), ("b", body), ("a", body)])
    first_part = next(parts)
    assert first_part == [("a", body)]
    client.submit(SOL, [{"custom_id": key, "body": value} for key, value in first_part])
    with pytest.raises(ValueError, match="duplicate"):
        next(parts)
    send.assert_called_once()


def test_batch_parts_allow_215_items(router: tuple[OpenRouter, Mock]) -> None:
    """Pack and post a single byte-compliant batch regardless of item count.

    :param router: Router and mocked HTTP request method.
    """
    client, send = router
    send.return_value = Mock(status_code=202, **{"json.return_value": {"id": "batch-fixture"}})
    body = request_body(SOL, "window", "question", batch=True)
    items = [(f"id-{index}", body) for index in range(215)]
    assert list(batch_parts(SOL, iter(items))) == [items]
    assert list(batch_parts(SOL, [])) == []
    payloads = [{"custom_id": key, "body": value} for key, value in items]
    assert client.submit(SOL, payloads) == "batch-fixture"
    assert json.loads(send.call_args.kwargs["data"])["requests"] == payloads
    send.assert_called_once()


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
