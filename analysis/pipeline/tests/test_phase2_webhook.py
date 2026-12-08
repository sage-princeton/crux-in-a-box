"""Exercise signed event ingress and replay without external services or listeners."""

import base64
import hmac
import io
import json
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from analysis.pipeline.phases.phase2_webhook import MAX_BODY_BYTES, ROUTE, SIGNATURE_HEADER, Receiver
from analysis.pipeline.phases.phase2_webhook.__main__ import WebhookHandler
from analysis.pipeline.phases.phase2_webhook.lambda_handler import handler
from analysis.pipeline.phases.phase2_webhook.storage import LocalSpool, S3Spool
from botocore.exceptions import ClientError

SECRET = "fixture-secret-not-a-real-credential"
NOW = 1792445705
EVENT = {
    "id": "evt_fixture",
    "object": "event",
    "type": "batch.completed",
    "created_at": NOW,
    "data": {"id": "batch_fixture"},
}
BODY = json.dumps(EVENT, indent=2).encode() + b"\n"


def signed(body: bytes = BODY, timestamp: int = NOW) -> str:
    """Sign the original bytes independently using the documented comma delimiter."""
    value = hmac.new(SECRET.encode(), str(timestamp).encode() + b"," + body, "sha256").hexdigest()
    return f"t={timestamp},v1={value}"


def test_local_spool_durably_accepts_exact_replay(tmp_path: Path) -> None:
    """Persist a private event and accept a newly signed retry without replacing it."""
    spool = LocalSpool(tmp_path / "private")
    receiver = Receiver(SECRET, spool)
    assert receiver.receive(signed(), BODY, now=NOW) == 204
    path = tmp_path / "private/events/evt_fixture.json"
    before = path.stat()
    assert receiver.receive(signed(timestamp=NOW + 400), BODY, now=NOW + 400) == 204
    assert path.read_bytes() == BODY
    assert path.stat().st_ino == before.st_ino and before.st_mode & 0o777 == 0o600
    changed = json.dumps({**EVENT, "data": {"id": "different"}}).encode()
    assert receiver.receive(signed(changed), changed, now=NOW) == 409
    assert path.read_bytes() == BODY


@pytest.mark.parametrize("delta, accepted", [(-301, False), (-300, True), (300, True), (301, False)])
def test_signed_timestamp_window(delta: int, accepted: bool) -> None:
    """Apply the inclusive five-minute window to both past and future signatures."""
    spool = Mock()
    status = Receiver(SECRET, spool).receive(signed(timestamp=NOW + delta), BODY, now=NOW)
    assert status == (204 if accepted else 401)
    assert spool.put.called is accepted


@pytest.mark.parametrize(
    "signature, body, status",
    [
        ("", BODY, 401),
        (signed(), BODY.rstrip(), 401),
        (signed() + ",v1=" + "f" * 64, BODY, 401),
        (signed(), b"{" * (MAX_BODY_BYTES + 1), 413),
        (signed(b"{"), b"{", 400),
    ],
)
def test_bad_signature_or_body_never_spooled(signature: str, body: bytes, status: int) -> None:
    """Reject absent, altered, ambiguous, oversized, and malformed deliveries."""
    spool = Mock()
    assert Receiver(SECRET, spool).receive(signature, body, now=NOW) == status
    spool.put.assert_not_called()


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "../escape"},
        {"type": "batch.running"},
        {"created_at": True},
        {"data": {"id": "batch_fixture", "results": ["private"]}},
        {"data": {"id": "bad/slash"}},
    ],
)
def test_signed_body_must_be_an_id_only_terminal_event(patch: dict) -> None:
    """A valid signature does not permit extra, nonterminal, or unsafe content."""
    spool = Mock()
    body = json.dumps({**EVENT, **patch}).encode()
    assert Receiver(SECRET, spool).receive(signed(body), body, now=NOW) == 400
    spool.put.assert_not_called()


@pytest.mark.parametrize(
    "previous, failure, status",
    [
        (None, None, 204),
        (BODY, 412, 204),
        (b"mismatched", 412, 409),
        (BODY, 409, 503),
        (BODY, 403, 503),
    ],
)
def test_s3_requires_conditional_write_and_exact_replay(
    previous: bytes | None, failure: int | None, status: int
) -> None:
    """Read a competing object only when a 412 establishes that it exists."""
    client = Mock()
    if failure:
        client.put_object.side_effect = ClientError({"ResponseMetadata": {"HTTPStatusCode": failure}}, "PutObject")
    stream = io.BytesIO(previous or b"")
    client.get_object.return_value = {"Body": stream}
    receiver = Receiver(SECRET, S3Spool(client, "private-bucket", "scanner/v1"))
    assert receiver.receive(signed(), BODY, now=NOW) == status
    put = client.put_object.call_args.kwargs
    assert put["IfNoneMatch"] == "*" and put["ServerSideEncryption"] == "AES256"
    assert put["Body"] == BODY and put["Key"] == "scanner/v1/events/evt_fixture.json"
    assert client.get_object.called is (failure == 412)
    assert stream.closed is (failure == 412)


@pytest.mark.parametrize(
    "request_line, extra, status",
    [
        (f"POST {ROUTE}", "", 204),
        (f"GET {ROUTE}", "", 501),
        (f"POST {ROUTE}?debug=true", "", 404),
        (f"POST /{ROUTE}", "", 404),
        ("POST /wrong", "", 404),
        (f"POST {ROUTE}", "Content-Length: 0\r\n", 400),
        (f"POST {ROUTE}", "Transfer-Encoding: chunked\r\n", 400),
    ],
)
def test_http_handler_emits_only_empty_status(request_line: str, extra: str, status: int) -> None:
    """Run the actual HTTP parser against in-memory streams without binding a port."""
    spool, socket = Mock(), Mock()
    server = Mock(receiver=Receiver(SECRET, spool))
    header = f"{request_line} HTTP/1.1\r\nContent-Length: {len(BODY)}\r\n{extra}"
    header += f"{SIGNATURE_HEADER}: {signed(timestamp=int(time.time()))}\r\n\r\n"
    wire = io.BytesIO()
    socket.makefile.return_value = io.BytesIO(header.encode() + BODY)
    socket.sendall.side_effect = wire.write
    WebhookHandler(socket, ("127.0.0.1", 0), server)
    response = wire.getvalue()
    assert response.startswith(f"HTTP/1.0 {status} ".encode()) and response.endswith(b"\r\n\r\n")
    assert b"Python" not in response and b"batch_fixture" not in response
    assert spool.put.called is (status == 204)


def test_lambda_gateway_preserves_signed_raw_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Store API Gateway binary-mode notifications with the same verification semantics."""
    monkeypatch.setenv("OPENROUTER_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("SCANNER_EVENT_DIR", str(tmp_path / "private"))
    monkeypatch.delenv("SCANNER_EVENT_BUCKET", raising=False)
    monkeypatch.delenv("SCANNER_EVENT_PREFIX", raising=False)
    event = {
        "rawPath": ROUTE,
        "requestContext": {"http": {"method": "POST"}},
        "headers": {SIGNATURE_HEADER.lower(): signed(timestamp=int(time.time()))},
        "body": base64.b64encode(BODY).decode(),
        "isBase64Encoded": True,
    }
    assert handler(event, None)["statusCode"] == 204
    assert (tmp_path / "private/events/evt_fixture.json").read_bytes() == BODY
