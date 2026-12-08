"""Serve the signed OpenRouter event inbox without exposing its stored events."""

import os
import re
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Timer
from typing import cast

from . import MAX_BODY_BYTES, ROUTE, SIGNATURE_HEADER, Receiver
from .storage import configured_spool

REQUEST_TIMEOUT = 10


class WebhookServer(HTTPServer):
    """Run one bounded request at a time without background workers or access logs."""

    def __init__(self, address: tuple[str, int], receiver: Receiver) -> None:
        """Bind the verified event receiver to the configured listening address."""
        self.receiver = receiver
        super().__init__(address, WebhookHandler)

    def handle_error(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        """Suppress request-specific exception traces and client details."""


class WebhookHandler(BaseHTTPRequestHandler):
    """Accept an exact POST route and send only an empty status response."""

    timeout = REQUEST_TIMEOUT

    def handle(self) -> None:
        """Bound the whole request, even if bytes arrive just before each socket timeout."""
        timer = Timer(REQUEST_TIMEOUT, self._expire)
        timer.daemon = True
        timer.start()
        try:
            super().handle()
        finally:
            timer.cancel()

    def _expire(self) -> None:
        """Stop a request after its absolute deadline."""
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def log_message(self, format: str, *args: object) -> None:
        """Suppress request logging, including untrusted paths and header errors."""

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Avoid echoing parser details or command strings to clients."""
        self._reply(code)

    def _reply(self, code: int) -> None:
        """Send an empty, non-cacheable response and close the connection."""
        self.send_response_only(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_POST(self) -> None:  # noqa: N802 - method name used by BaseHTTPRequestHandler
        """Verify constraints before reading a bounded raw request body."""
        # BaseHTTPRequestHandler normalizes a leading double slash; require the raw target too.
        if self.path != ROUTE or self.requestline.split()[1] != ROUTE:
            self._reply(HTTPStatus.NOT_FOUND)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]) or "Transfer-Encoding" in self.headers:
            self._reply(HTTPStatus.BAD_REQUEST)
            return
        length = int(lengths[0])
        if length > MAX_BODY_BYTES:
            self._reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        signature = self.headers.get_all(SIGNATURE_HEADER, [])
        if len(signature) != 1:
            self._reply(HTTPStatus.UNAUTHORIZED)
            return
        body = self.rfile.read(length)
        receiver = cast(WebhookServer, self.server).receiver
        self._reply(receiver.receive(signature[0], body) if len(body) == length else HTTPStatus.BAD_REQUEST)


def main() -> None:
    """Configure a loopback-default HTTP listener for an external HTTPS ingress."""
    try:
        receiver = Receiver(os.environ.get("OPENROUTER_WEBHOOK_SECRET", ""), configured_spool())
        address = os.environ.get("SCANNER_WEBHOOK_HOST", "127.0.0.1")
        port = int(os.environ.get("SCANNER_WEBHOOK_PORT", "8080"))
        with WebhookServer((address, port), receiver) as server:
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except Exception:
        raise SystemExit("Could not start or serve the scanner webhook; check its private configuration") from None


if __name__ == "__main__":
    main()
