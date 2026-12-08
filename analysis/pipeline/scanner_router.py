"""Build and send pinned OpenRouter requests for structured scanner findings."""

import json
import re
from collections.abc import Iterable, Iterator
from copy import deepcopy
from ipaddress import ip_address
from types import MappingProxyType
from typing import Any, Literal, TypeGuard
from urllib.parse import urlsplit

import requests  # type: ignore[import, import-untyped]

from .scanner_results import LEGACY_FORMAT, RESULT_SCHEMAS

SONNET = "anthropic/claude-sonnet-5.5"
SOL = "openai/gpt-6.2-sol"
NEON = "google/gemini-4-neon"
ROUTES = (
    SONNET,
    SOL,
    # NEON,
)
PROVIDERS = MappingProxyType({SONNET: "Anthropic", SOL: "OpenAI", NEON: "Google"})
PILOT_ROUTES = (*ROUTES, NEON)
CALLBACK_PATH = "/webhooks/openrouter-batch"
MAX_OUTPUT_TOKENS = 12_000
TIMEOUT = (10, 300)
API_BASE = "https://openrouter.ai/api/v1"
BATCH_ENDPOINT = "/v1/chat/completions"
BATCH_COMPLETION_WINDOW = "24h"
BATCH_MAX_BYTES = 200_000_000
BATCH_SUFFIX = b"]}"
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def transport_for(model: str, *, models: tuple[str, ...] = ROUTES) -> Literal["batch"]:
    """Return the preferred transport for a supported model.

    :param model: Exact OpenRouter scanner model slug.
    :param models: Models enabled for this scanner run.
    :returns: Native batch transport for new plans.
    :raises ValueError: The model slug is not supported.
    """
    if not isinstance(model, str) or model not in PROVIDERS or model not in models:
        raise ValueError("Unsupported scanner model")
    return "batch"


def request_body(
    model: str,
    prefix: str,
    question: str,
    *,
    batch: bool,
    result_format: str = LEGACY_FORMAT,
    models: tuple[str, ...] = ROUTES,
) -> dict[str, Any]:
    """Build a native batch item body without altering prompt text.

    :param model: Exact OpenRouter scanner model slug.
    :param prefix: Rendered base prompt and shared log window.
    :param question: Rendered question to append as a separate message.
    :param batch: Must be True; synchronous scanner requests are unsupported.
    :param result_format: Pinned response format name.
    :param models: Models enabled for this scanner run.
    :returns: A fresh structured-output request body.
    :raises ValueError: The route or prompt inputs are invalid.
    """
    transport_for(model, models=models)
    if batch is not True:
        raise ValueError("Scanner requests require native batching")
    if not isinstance(prefix, str) or not prefix or not isinstance(question, str) or not question:
        raise ValueError("Scanner prefix and question must be nonempty strings")
    if result_format not in RESULT_SCHEMAS:
        raise ValueError("Unsupported scanner response format")
    block: dict[str, Any] = {"type": "text", "text": prefix}
    if model == SONNET:
        block["cache_control"] = {"type": "ephemeral"}
    return {
        "messages": [{"role": "user", "content": [block]}, {"role": "user", "content": question}],
        "reasoning": {"effort": "minimal"},
        "max_tokens": MAX_OUTPUT_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": result_format, "strict": True, "schema": deepcopy(RESULT_SCHEMAS[result_format])},
        },
    }


def _validate_body(model: str, body: dict[str, Any], models: tuple[str, ...]) -> None:
    """Reject hand-edited request options, including routing overrides or tools.

    :param model: Exact OpenRouter scanner model slug.
    :param body: Request body to validate without mutation.
    :param models: Models enabled for this scanner run.
    :raises ValueError: The request does not match the pinned configuration.
    """
    try:
        prefix = body["messages"][0]["content"][0]["text"]
        question = body["messages"][1]["content"]
        result_format = body["response_format"]["json_schema"]["name"]
    except (IndexError, KeyError, TypeError):
        raise ValueError("Invalid scanner request body") from None
    if not isinstance(result_format, str) or body != request_body(
        model, prefix, question, batch=True, result_format=result_format, models=models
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


def callback_host(url: str) -> str:
    """Validate an exact HTTPS callback URL and return its host for DNS verification.

    :param url: Callback URL without credentials, query, fragment or custom port.
    :returns: Host to resolve before submission.
    :raises ValueError: Callback is not in the supported public form.
    """
    try:
        host = urlsplit(url).hostname
    except ValueError:
        raise ValueError("Invalid scanner HTTPS callback URL") from None
    if not host or url != f"https://{host}{CALLBACK_PATH}" or len(host) > 253:
        raise ValueError("Invalid scanner HTTPS callback URL")
    try:
        address = ip_address(host)
    except ValueError:
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host):
            raise ValueError("Invalid scanner HTTPS callback host") from None
    else:
        if not address.is_global or address.is_multicast:
            raise ValueError("Scanner callback must use a public HTTPS host")
    return host


def _batch_prefix(model: str, *, models: tuple[str, ...] = ROUTES, callback_url: str | None = None) -> bytes:
    """Encode the fixed portion of a batch, ending at the opening request bracket.

    :param model: Supported model slug.
    :param models: Models enabled for this scanner run.
    :param callback_url: Optional HTTPS webhook destination.
    :returns: Bytes common to every batch of this model.
    Unsupported models and malformed callback URLs are rejected before encoding.
    """
    transport_for(model, models=models)
    envelope: dict[str, Any] = {
        "endpoint": BATCH_ENDPOINT,
        "model": model,
        "provider": {"only": [PROVIDERS[model]], "allow_fallbacks": False},
        "completion_window": BATCH_COMPLETION_WINDOW,
    }
    if callback_url is not None:
        callback_host(callback_url)
        envelope["callback_url"] = callback_url
    envelope["requests"] = []
    return _json_bytes(envelope)[: -len(BATCH_SUFFIX)]


def _batch_item(model: str, item: dict, seen: set[str], *, models: tuple[str, ...] = ROUTES) -> bytes:
    """Validate and encode one item, recording its identity in the supplied set.

    :param model: Supported model slug.
    :param item: Batch item with a custom ID and pinned request body.
    :param seen: IDs already encountered.
    :param models: Models enabled for this scanner run.
    :returns: Exact bytes of the encoded item.
    :raises ValueError: The item is invalid or its ID repeats.
    """
    if not isinstance(item, dict) or item.keys() != {"custom_id", "body"}:
        raise ValueError("Invalid scanner batch item")
    custom_id = item["custom_id"]
    if not _is_safe_id(custom_id) or custom_id in seen:
        raise ValueError("Invalid or duplicate scanner batch item ID")
    _validate_body(model, item["body"], models)
    seen.add(custom_id)
    return _json_bytes(item)


def batch_parts(
    model: str, items: Iterable[tuple[str, dict]], *, models: tuple[str, ...] = ROUTES, callback_url: str | None = None
) -> Iterator[list[tuple[str, dict]]]:
    """Pack items in order up to the inclusive native batch wire-size limit.

    Retain one partition of bodies and one lookahead, plus IDs for duplicate
    checks. A malformed or oversized item can raise after earlier partitions
    were yielded and submitted. There is no local item-count cap.

    :param model: Supported model slug.
    :param items: Stable logical item IDs and pinned request bodies.
    :param models: Models enabled for this scanner run.
    :param callback_url: Optional webhook included in the wire-size calculation.
    :yields: Nonempty partitions ready for submission.
    :raises ValueError: The route or any item is invalid or cannot fit on its own.
    """
    overhead = len(_batch_prefix(model, models=models, callback_url=callback_url)) + len(BATCH_SUFFIX)
    seen: set[str] = set()
    part: list[tuple[str, dict]] = []
    size = overhead
    for key, body in items:
        item_size = len(_batch_item(model, {"custom_id": key, "body": body}, seen, models=models))
        if overhead + item_size > BATCH_MAX_BYTES:
            raise ValueError("Scanner batch item exceeds encoded size limit")
        if size + bool(part) + item_size > BATCH_MAX_BYTES:
            yield part
            part = []
            size = overhead
        size += bool(part) + item_size
        part.append((key, body))
    if part:
        yield part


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

    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        models: tuple[str, ...] = ROUTES,
        callback_url: str | None = None,
    ) -> None:
        """Use an explicit API key and optionally a trusted HTTP session.

        :param api_key: OpenRouter credential used as a bearer token.
        :param session: Optional trusted HTTP session, without configured retries.
        :param models: Models enabled for this scanner run.
        :param callback_url: Optional HTTPS webhook registered on every POST.
        :raises ValueError: The credential is empty or contains whitespace.
        """
        if not api_key or any(char.isspace() for char in api_key):
            raise ValueError("Invalid OpenRouter credential")
        self._headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        self._session = requests.Session() if session is None else session
        if callback_url is not None:
            callback_host(callback_url)
        self._models, self._callback_url = models, callback_url

    def submit(self, model: str, items: Iterable[dict[str, Any]]) -> str:
        """Submit one batch and return its ID.

        :param model: Supported batch model slug.
        :param items: Unique ``custom_id``/``body`` items.
        :returns: The accepted OpenRouter batch identifier.
        :raises ValueError: The model or batch items are invalid.
        :raises RouterError: OpenRouter did not return a usable batch ID.
        """
        prefix = _batch_prefix(model, models=self._models, callback_url=self._callback_url)
        encoded: list[bytes] = []
        seen: set[str] = set()
        size = len(prefix) + len(BATCH_SUFFIX)
        for item in items:
            payload = _batch_item(model, item, seen, models=self._models)
            size += bool(encoded) + len(payload)
            if size > BATCH_MAX_BYTES:
                raise ValueError("Scanner batch exceeds encoded size limit")
            encoded.append(payload)
        if not encoded:
            raise ValueError("Scanner batch must not be empty")
        segments = [prefix, encoded[0]]
        for payload in encoded[1:]:
            segments.extend((b",", payload))
        batch = b"".join((*segments, BATCH_SUFFIX))
        response = self._request(body=batch)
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
        response = self._request(batch_id=batch_id)
        if response.get("id") != batch_id or not isinstance(response.get("status"), str):
            raise RouterError("OpenRouter did not return the requested batch")
        return response

    def key_info(self) -> dict[str, Any]:
        """Fetch metadata for the current inference key without transmitting any log data.

        :returns: Provider metadata, not intended for logging.
        """
        return self._request(key_info=True)

    def _request(
        self, *, batch_id: str | None = None, body: bytes | None = None, key_info: bool = False
    ) -> dict[str, Any]:
        """Perform one bounded request and sanitize transport and decode errors.

        :param batch_id: Validated batch receipt for a poll GET, or None for submission.
        :param body: Pre-encoded batch bytes for POST, or None for a poll GET.
        :param key_info: Whether to GET the fixed inference-key metadata endpoint.
        :returns: The decoded JSON response object.
        :raises RouterError: OpenRouter did not return a successful JSON object.
        """
        submitting = body is not None
        method = "POST" if submitting else "GET"
        path = "/key" if key_info else "/batches" if submitting else f"/batches/{batch_id}"
        headers = self._headers
        if submitting:
            headers = {**headers, "Content-Type": "application/json"}
        try:
            response = self._session.request(
                method, API_BASE + path, headers=headers, timeout=TIMEOUT, allow_redirects=False, data=body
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
