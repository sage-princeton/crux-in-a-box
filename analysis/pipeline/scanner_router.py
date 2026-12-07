"""Build and send pinned OpenRouter requests for structured scanner findings."""

import hashlib
import re
from collections.abc import Iterable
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
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def transport_for(model: str) -> Literal["sync", "batch"]:
    """Return the preferred transport for a supported model.

    :param model: Exact OpenRouter scanner model slug.
    :returns: The preferred transport, ``sync`` or ``batch``.
    :raises ValueError: The model slug is not supported.
    """
    if not isinstance(model, str) or model not in PROVIDERS:
        raise ValueError("Unsupported scanner model")
    return "sync" if model == SONNET else "batch"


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
    :param batch: Omit per-item routing and caching for native batches.
    :param result_format: Pinned response format name.
    :returns: A fresh structured-output request body.
    :raises ValueError: The route or prompt inputs are invalid.
    """
    transport = transport_for(model)
    if batch and transport != "batch":
        raise ValueError("Scanner model does not support batch dispatch")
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
    if not batch:
        body.update(model=model, provider=_provider(model))
        if model == SONNET:
            block["cache_control"] = {"type": "ephemeral"}
        elif model == SOL:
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
        if transport_for(model) != "batch":
            raise ValueError("Scanner model does not support batch dispatch")
        requests_by_id: dict[str, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict) or item.keys() != {"custom_id", "body"}:
                raise ValueError("Invalid scanner batch item")
            custom_id = item["custom_id"]
            if not _is_safe_id(custom_id) or custom_id in requests_by_id:
                raise ValueError("Invalid or duplicate scanner batch item ID")
            _validate_body(model, item["body"], batch=True)
            requests_by_id[custom_id] = item
        if not requests_by_id:
            raise ValueError("Scanner batch must not be empty")
        batch = {
            "endpoint": BATCH_ENDPOINT,
            "model": model,
            "provider": _provider(model),
            "requests": list(requests_by_id.values()),
        }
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

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Perform one bounded request and sanitize transport and decode errors.

        :param method: HTTP method.
        :param path: API path relative to the fixed OpenRouter base URL.
        :param body: Optional JSON request object.
        :returns: The decoded JSON response object.
        :raises RouterError: OpenRouter did not return a successful JSON object.
        """
        submitting = method == "POST"
        try:
            response = self._session.request(
                method, API_BASE + path, headers=self._headers, json=body, timeout=TIMEOUT, allow_redirects=False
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
