"""Authenticate OpenRouter batch notifications before handing them to the private spool."""

import hmac
import json
import re
import time
from http import HTTPStatus
from typing import Protocol

ROUTE = "/webhooks/openrouter-batch"
SIGNATURE_HEADER = "X-OpenRouter-Signature"
MAX_BODY_BYTES = 16_384
MAX_SIGNATURE_AGE = 300
EVENT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
EVENT_TYPES = frozenset({"batch.completed", "batch.failed", "batch.expired", "batch.cancelled"})
_SIGNATURE = re.compile(r"t=([0-9]{1,12}),[ \t]*v1=([0-9a-f]{64})")


class EventCollision(Exception):
    """A verified event ID already names a different body."""


class EventSpool(Protocol):
    """Write private, immutable event bytes."""

    def put(self, event_id: str, body: bytes) -> None:
        """Durably write a new event or accept its exact retry."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject JSON objects with ambiguous duplicate keys."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def valid_event_id(value: object) -> bool:
    """Check the bounded path-safe syntax of a signed event or batch identifier."""
    return isinstance(value, str) and EVENT_ID.fullmatch(value) is not None


def _event_id(body: bytes) -> str:
    """Extract the signed event ID only from OpenRouter's ID-only terminal envelope."""
    event = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(event, dict) or set(event) != {"id", "object", "type", "created_at", "data"}:
        raise ValueError("Invalid event envelope")
    data = event["data"]
    if (
        not valid_event_id(event["id"])
        or event["object"] != "event"
        or not isinstance(event["type"], str)
        or event["type"] not in EVENT_TYPES
        or type(event["created_at"]) is not int
        or not 0 < event["created_at"] < 10**12
        or not isinstance(data, dict)
        or set(data) != {"id"}
        or not valid_event_id(data["id"])
    ):
        raise ValueError("Invalid batch event")
    return event["id"]


class Receiver:
    """Check raw-body HMAC before parsing and write only authenticated batch hints."""

    def __init__(self, secret: str, spool: EventSpool) -> None:
        """Bind the dedicated webhook secret and private destination."""
        if not secret or not secret.strip():
            raise ValueError("Configure OPENROUTER_WEBHOOK_SECRET")
        self._secret = secret.encode("utf-8")
        self._spool = spool

    def receive(self, signature: str, body: bytes, *, now: float | None = None) -> HTTPStatus:
        """Return an HTTP status without exposing the signature, event, or storage errors."""
        if len(body) > MAX_BODY_BYTES:
            return HTTPStatus.REQUEST_ENTITY_TOO_LARGE
        if not self._verified(signature, body, time.time() if now is None else now):
            return HTTPStatus.UNAUTHORIZED
        try:
            event_id = _event_id(body)
        except (ValueError, RecursionError):
            return HTTPStatus.BAD_REQUEST
        try:
            self._spool.put(event_id, body)
        except EventCollision:
            return HTTPStatus.CONFLICT
        except Exception:
            return HTTPStatus.SERVICE_UNAVAILABLE
        return HTTPStatus.NO_CONTENT

    def _verified(self, signature: str, body: bytes, now: float) -> bool:
        """Implement the quickstart's HMAC-SHA256 over the timestamp, comma, and raw bytes."""
        match = _SIGNATURE.fullmatch(signature)
        if match is None or abs(int(match[1]) - now) > MAX_SIGNATURE_AGE:
            return False
        expected = hmac.digest(self._secret, match[1].encode("ascii") + b"," + body, "sha256").hex()
        return hmac.compare_digest(expected, match[2])
