"""Build and send pinned OpenRouter requests for structured scanner findings."""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from copy import deepcopy
from types import MappingProxyType
from typing import Any, Literal, TypeGuard

import requests  # type: ignore[import, import-untyped]

from .scanner_results import LEGACY_FORMAT, RESULT_SCHEMAS

SONNET = "anthropic/claude-sonnet-5.5"
SOL = "openai/gpt-6.2-sol"
NEON = "google/gemini-4-neon"
ROUTES = (SONNET, SOL, NEON)
PROVIDERS = MappingProxyType({SONNET: "Anthropic", SOL: "OpenAI", NEON: "Google"})
MAX_OUTPUT_TOKENS = 12_000
TIMEOUT = (10, 300)
API_BASE = "https://openrouter.ai/api/v1"
BATCH_ENDPOINT = "/v1/chat/completions"
BATCH_COMPLETION_WINDOW = "24h"
BATCH_MAX_BYTES = 200_000_000
BATCH_MAX_ITEMS = 40
BATCH_SUFFIX = b"]}"
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def transport_for(model: str) -> Literal["batch"]:
    """Return the preferred transport for a supported model.

    :param model: Exact OpenRouter scanner model slug.
    :returns: Native batch transport for new plans.
    :raises ValueError: The model slug is not supported.
    """
    if not isinstance(model, str) or model not in PROVIDERS:
        raise ValueError("Unsupported scanner model")
    return "batch"


def _provider(model: str) -> dict[str, Any]:
    """Pin one provider with no fallback and require requested parameters.

    :param model: A supported OpenRouter scanner model slug.
    :returns: The pinned OpenRouter provider preferences.
    """
    return {"only": [PROVIDERS[model]], "allow_fallbacks": False, "require_parameters": True}


def request_body(
    model: str, prefix: str, question: str, *, batch: bool, result_format: str = LEGACY_FORMAT
) -> dict[str, Any]:
    """Build a sync request or a batch item body without altering prompt text.

    :param model: Exact OpenRouter scanner model slug.
    :param prefix: Rendered base prompt and shared log window.
    :param question: Rendered question to append as a separate message.
    :param batch: Put routing on the batch envelope and retain only native cache metadata.
    :param result_format: Pinned response format name.
    :returns: A fresh structured-output request body.
    :raises ValueError: The route or prompt inputs are invalid.
    """
    transport_for(model)
    if not isinstance(prefix, str) or not prefix or not isinstance(question, str) or not question:
        raise ValueError("Scanner prefix and question must be nonempty strings")
    if result_format not in RESULT_SCHEMAS:
        raise ValueError("Unsupported scanner response format")
    block: dict[str, Any] = {"type": "text", "text": prefix}
    body: dict[str, Any] = {
        "messages": [{"role": "user", "content": [block]}, {"role": "user", "content": question}],
        "reasoning": {"effort": "minimal"},
        "max_tokens": MAX_OUTPUT_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": result_format, "strict": True, "schema": deepcopy(RESULT_SCHEMAS[result_format])},
        },
    }
    if model == SONNET:
        block["cache_control"] = {"type": "ephemeral"}
    if not batch:
        body.update(model=model, provider=_provider(model))
        if model == SOL:
            block["prompt_cache_breakpoint"] = {"mode": "explicit"}
            body["prompt_cache_options"] = {"mode": "explicit"}
            body["prompt_cache_key"] = hashlib.sha256(prefix.encode("utf-8")).hexdigest()[:32]
    return body


def _validate_body(model: str, body: dict[str, Any], *, batch: bool) -> None:
    """Reject hand-edited request options, including routing overrides or tools.

    :param model: Exact OpenRouter scanner model slug.
    :param body: Request body to validate without mutation.
    :param batch: Whether the request is a batch item.
    :raises ValueError: The request does not match the pinned configuration.
    """
    try:
        prefix = body["messages"][0]["content"][0]["text"]
        question = body["messages"][1]["content"]
        result_format = body["response_format"]["json_schema"]["name"]
    except (IndexError, KeyError, TypeError):
        raise ValueError("Invalid scanner request body") from None
    if not isinstance(result_format, str) or body != request_body(
        model, prefix, question, batch=batch, result_format=result_format
    ):
        raise ValueError("Scanner request body does not match the pinned configuration")


def _is_safe_id(value: object) -> TypeGuard[str]:
    """Allow only URL path-safe IDs and provider-compatible item IDs.

    :param value: Untrusted identifier received or supplied by the caller.
    :returns: Whether the value is a nonempty path-safe string.
    """
    return isinstance(value, str) and SAFE_ID.fullmatch(value) is not None


def _json_bytes(value: dict) -> bytes:
    """Encode one object as compact UTF-8 JSON without exposing malformed content.

    :param value: Batch envelope or item.
    :returns: Exact UTF-8 JSON bytes.
    :raises ValueError: The object cannot be encoded.
    """
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        raise ValueError("Invalid scanner batch JSON") from None


def _batch_prefix(model: str) -> bytes:
    """Encode the fixed portion of a batch, ending at the opening request bracket.

    :param model: Supported model slug.
    :returns: Bytes common to every batch of this model.
    :raises ValueError: The model is unsupported.
    """
    transport_for(model)
    envelope = {
        "endpoint": BATCH_ENDPOINT,
        "model": model,
        "provider": {"only": [PROVIDERS[model]], "allow_fallbacks": False},
        "completion_window": BATCH_COMPLETION_WINDOW,
        "requests": [],
    }
    return _json_bytes(envelope)[: -len(BATCH_SUFFIX)]


def _batch_item(model: str, item: dict, seen: set[str]) -> bytes:
    """Validate and encode one item, recording its identity in the supplied set.

    :param model: Supported model slug.
    :param item: Batch item with a custom ID and pinned request body.
    :param seen: IDs already encountered.
    :returns: Exact bytes of the encoded item.
    :raises ValueError: The item is invalid or its ID repeats.
    """
    if not isinstance(item, dict) or item.keys() != {"custom_id", "body"}:
        raise ValueError("Invalid scanner batch item")
    custom_id = item["custom_id"]
    if not _is_safe_id(custom_id) or custom_id in seen:
        raise ValueError("Invalid or duplicate scanner batch item ID")
    _validate_body(model, item["body"], batch=True)
    seen.add(custom_id)
    return _json_bytes(item)


def batch_parts(model: str, items: Iterable[tuple[str, dict]]) -> Iterator[list[tuple[str, dict]]]:
    """Pack items in order under the exact native batch wire-size and count limits.

    All items are checked before the first partition is yielded, so a late
    oversized singleton cannot cause partial submission by a streaming caller.

    :param model: Supported model slug.
    :param items: Stable logical item IDs and pinned request bodies.
    :yields: Nonempty partitions ready for submission.
    :raises ValueError: The route or any item is invalid or cannot fit on its own.
    """
    overhead = len(_batch_prefix(model)) + len(BATCH_SUFFIX)
    seen: set[str] = set()
    parts: list[list[tuple[str, dict]]] = []
    part: list[tuple[str, dict]] = []
    size = overhead
    for key, body in items:
        item_size = len(_batch_item(model, {"custom_id": key, "body": body}, seen))
        if overhead + item_size >= BATCH_MAX_BYTES:
            raise ValueError("Scanner batch item exceeds encoded size limit")
        if len(part) == BATCH_MAX_ITEMS or size + bool(part) + item_size >= BATCH_MAX_BYTES:
            parts.append(part)
            part = []
            size = overhead
        size += bool(part) + item_size
        part.append((key, body))
    if part:
        parts.append(part)
    yield from parts


class RouterError(RuntimeError):
    """Report a transport or protocol failure without including gateway payloads."""

    def __init__(self, message: str, *, status_code: int | None = None, possibly_submitted: bool = False) -> None:
        """Keep the safe error summary, HTTP status, and reconciliation flag.

        :param message: Sanitized error summary.
        :param status_code: HTTP status, if known.
        :param possibly_submitted: Whether the POST may have reached the provider.
        """
        super().__init__(message)
        self.status_code = status_code
        self.possibly_submitted = possibly_submitted


class OpenRouter:
    """Send requests to the fixed OpenRouter origin without retries or redirects."""

    def __init__(self, api_key: str, *, session: requests.Session | None = None) -> None:
        """Use an explicit API key and optionally a trusted HTTP session.

        :param api_key: OpenRouter credential used as a bearer token.
        :param session: Optional trusted HTTP session, without configured retries.
        :raises ValueError: The credential is empty or contains whitespace.
        """
        if not api_key or any(char.isspace() for char in api_key):
            raise ValueError("Invalid OpenRouter credential")
        self._headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        self._session = requests.Session() if session is None else session

    def complete(self, body: dict[str, Any]) -> dict[str, Any]:
        """Send one sync request and preserve the decoded envelope for accounting.

        :param body: Pinned sync request from :func:`request_body`.
        :returns: The decoded envelope, even for a malformed or failed completion.
        :raises TypeError: The request body or model field has the wrong type.
        """
        if not isinstance(body, dict):
            raise TypeError("Invalid scanner request body")
        model = body.get("model")
        if not isinstance(model, str):
            raise TypeError("Unsupported scanner model")
        _validate_body(model, body, batch=False)
        return self._request("POST", "/chat/completions", body)

    def submit(self, model: str, items: Iterable[dict[str, Any]]) -> str:
        """Submit one batch and return its ID.

        :param model: Supported batch model slug.
        :param items: Unique ``custom_id``/``body`` items.
        :returns: The accepted OpenRouter batch identifier.
        :raises ValueError: The model or batch items are invalid.
        :raises RouterError: OpenRouter did not return a usable batch ID.
        """
        prefix = _batch_prefix(model)
        encoded: list[bytes] = []
        seen: set[str] = set()
        size = len(prefix) + len(BATCH_SUFFIX)
        for item in items:
            if len(encoded) == BATCH_MAX_ITEMS:
                raise ValueError("Scanner batch exceeds item count limit")
            payload = _batch_item(model, item, seen)
            size += bool(encoded) + len(payload)
            if size >= BATCH_MAX_BYTES:
                raise ValueError("Scanner batch exceeds encoded size limit")
            encoded.append(payload)
        if not encoded:
            raise ValueError("Scanner batch must not be empty")
        segments = [prefix, encoded[0]]
        for payload in encoded[1:]:
            segments.extend((b",", payload))
        batch = b"".join((*segments, BATCH_SUFFIX))
        response = self._request("POST", "/batches", batch)
        batch_id = response.get("id")
        if not _is_safe_id(batch_id):
            raise RouterError("OpenRouter did not return a valid batch ID", possibly_submitted=True)
        return batch_id

    def poll(self, batch_id: str) -> dict[str, Any]:
        """Fetch one batch snapshot, leaving results and terminal errors intact.

        :param batch_id: OpenRouter ID returned by :meth:`submit`.
        :returns: The decoded batch envelope, including status and any results.
        :raises ValueError: The ID is invalid.
        :raises RouterError: OpenRouter did not return the requested batch.
        """
        if not _is_safe_id(batch_id):
            raise ValueError("Invalid OpenRouter batch ID")
        response = self._request("GET", f"/batches/{batch_id}")
        if response.get("id") != batch_id or not isinstance(response.get("status"), str):
            raise RouterError("OpenRouter did not return the requested batch")
        return response

    def _request(self, method: str, path: str, body: dict[str, Any] | bytes | None = None) -> dict[str, Any]:
        """Perform one bounded request and sanitize transport and decode errors.

        :param method: HTTP method.
        :param path: API path relative to the fixed OpenRouter base URL.
        :param body: Optional JSON request object or pre-encoded batch bytes.
        :returns: The decoded JSON response object.
        :raises RouterError: OpenRouter did not return a successful JSON object.
        """
        submitting = method == "POST"
        headers = self._headers
        payload: dict[str, Any] = {"json": body}
        if isinstance(body, bytes):
            headers = {**headers, "Content-Type": "application/json"}
            payload = {"data": body}
        try:
            response = self._session.request(
                method, API_BASE + path, headers=headers, timeout=TIMEOUT, allow_redirects=False, **payload
            )
        except requests.RequestException:
            raise RouterError("OpenRouter transport failed", possibly_submitted=submitting) from None
        status = response.status_code
        if not 200 <= status < 300:
            ambiguous = not 400 <= status < 500 or status in {408, 409}
            raise RouterError(
                f"OpenRouter returned HTTP {status}", status_code=status, possibly_submitted=submitting and ambiguous
            )
        try:
            result = response.json()
        except ValueError:
            result = None
        if not isinstance(result, dict):
            raise RouterError("OpenRouter returned invalid JSON", status_code=status, possibly_submitted=submitting)
        return result
