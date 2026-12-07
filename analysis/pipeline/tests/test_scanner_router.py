"""Verify the scanner router against mocked OpenRouter traffic."""

from typing import cast
from unittest.mock import Mock

import pytest
import requests  # type: ignore[import, import-untyped]
from analysis.pipeline.scan_catalog_config import EVENT_SCHEMA
from analysis.pipeline.scanner_results import EVENT_FORMAT, SCHEMA
from analysis.pipeline.scanner_router import (
    NEON,
    SOL,
    SONNET,
    OpenRouter,
    RouterError,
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
    ("model", "provider", "transport"),
    [(SONNET, "Anthropic", "sync"), (SOL, "OpenAI", "batch"), (NEON, "Google", "batch")],
)
def test_sync_body_preserves_text_and_pins_provider(model: str, provider: str, transport: str) -> None:
    """All routes use the same literal inputs and strict result schema.

    :param model: Expected OpenRouter model slug.
    :param provider: Expected provider name.
    :param transport: Expected preferred transport.
    """
    body = request_body(model, " Logs…\n", " Question? ", batch=False)
    assert body["messages"][0]["content"][0]["text"] == " Logs…\n"
    assert body["messages"][1]["content"] == " Question? "
    assert body["model"] == model
    assert body["provider"] == {"only": [provider], "allow_fallbacks": False, "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True and schema["schema"] == SCHEMA
    assert body["max_tokens"] == 12_000
    assert transport_for(model) == transport


def test_cache_metadata_is_per_route_and_sync_only() -> None:
    """Reuse the Sol prefix cache across questions and omit cache for Neon and batches."""
    sol = request_body(SOL, "window", "one", batch=False)
    assert sol["prompt_cache_key"] == request_body(SOL, "window", "two", batch=False)["prompt_cache_key"]
    assert sol["prompt_cache_key"] != request_body(SOL, "different", "one", batch=False)["prompt_cache_key"]
    assert sol["prompt_cache_options"] == {"mode": "explicit"}
    assert sol["messages"][0]["content"][0]["prompt_cache_breakpoint"] == {"mode": "explicit"}
    sonnet = request_body(SONNET, "window", "one", batch=False)
    assert sonnet["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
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


@pytest.mark.parametrize(("model", "provider"), [(SOL, "OpenAI"), (NEON, "Google")])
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
    item = {"custom_id": "work_1", "body": request_body(model, "window", "question", batch=True)}
    assert client.poll(client.submit(model, iter([item]))) == snapshot
    post, get = send.call_args_list
    assert post.args == ("POST", "https://openrouter.ai/api/v1/batches")
    assert post.kwargs["json"] == {
        "endpoint": "/v1/chat/completions",
        "model": model,
        "provider": {"only": [provider], "allow_fallbacks": False, "require_parameters": True},
        "requests": [item],
    }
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
    with pytest.raises(ValueError, match="does not support batch"):
        client.submit(SONNET, [item])
    with pytest.raises(ValueError, match="Invalid OpenRouter batch ID"):
        client.poll("../other")
    with pytest.raises(ValueError, match="Unsupported scanner model"):
        transport_for("openrouter/auto")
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
