"""Adapt an API Gateway v2 request to the same raw-byte webhook receiver."""

import base64
import binascii
import os
from http import HTTPStatus
from typing import Any

from . import MAX_BODY_BYTES, ROUTE, SIGNATURE_HEADER, Receiver
from .storage import configured_spool


def _receive(event: dict[str, Any]) -> HTTPStatus:
    """Validate routing and decode only the API Gateway transport encoding."""
    if event.get("rawPath") != ROUTE or event.get("rawQueryString"):
        return HTTPStatus.NOT_FOUND
    if event.get("requestContext", {}).get("http", {}).get("method") != "POST":
        return HTTPStatus.METHOD_NOT_ALLOWED
    headers = event.get("headers") or {}
    signatures = [value for name, value in headers.items() if name.lower() == SIGNATURE_HEADER.lower()]
    if len(signatures) != 1 or not isinstance(signatures[0], str):
        return HTTPStatus.UNAUTHORIZED
    body = event.get("body")
    if not isinstance(body, str):
        return HTTPStatus.BAD_REQUEST
    is_base64 = event.get("isBase64Encoded") is True
    if len(body) > (4 * ((MAX_BODY_BYTES + 2) // 3) if is_base64 else MAX_BODY_BYTES):
        return HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    try:
        raw = base64.b64decode(body, validate=True) if is_base64 else body.encode("utf-8")
    except (binascii.Error, ValueError):
        return HTTPStatus.BAD_REQUEST
    return Receiver(os.environ.get("OPENROUTER_WEBHOOK_SECRET", ""), configured_spool()).receive(signatures[0], raw)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Return a bodyless API Gateway v2 response without logging input or credentials."""
    try:
        status = _receive(event)
    except Exception:
        status = HTTPStatus.SERVICE_UNAVAILABLE
    return {"statusCode": int(status), "headers": {"cache-control": "no-store"}, "body": ""}
