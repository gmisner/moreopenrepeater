"""Stdlib HTTP server for a module's `/health`, `/metrics`, `/manifest` and `/status`.

Stage 4 of #221 (#230). Every optional module declares a `health_port` on its
manifest and serves these paths there. The server uses the standard library
only (no FastAPI): the same rule as the core's control socket. It never
touches radio, audio or PTT devices.
"""
from __future__ import annotations

import socket
import socketserver
import ssl
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable, Optional
from urllib.parse import urlparse

from .health import HealthReport
from .manifest import ModuleAnnounce
from .metrics import Metrics
from .status import ModuleStatus

MAX_BODY = 16 * 1024
SSL_HANDSHAKE_TIMEOUT_S = 10.0


class _TlsHandshakeThreadingMixIn:
    """Perform TLS handshakes in the worker thread, not on the accept path."""

    ssl_context: ssl.SSLContext | None = None
    ssl_handshake_timeout_s: float = SSL_HANDSHAKE_TIMEOUT_S

    def process_request_thread(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        if self.ssl_context is not None:
            try:
                request.settimeout(self.ssl_handshake_timeout_s)
                request = self.ssl_context.wrap_socket(request, server_side=True)
            except (TimeoutError, ssl.SSLError, OSError):
                try:
                    request.close()
                except OSError:
                    pass
                return
        super().process_request_thread(request, client_address)


class _ModuleHttpServer(_TlsHandshakeThreadingMixIn, socketserver.ThreadingMixIn, HTTPServer):
    """Threading HTTP server that does not call ``getfqdn`` on bind.

    ``HTTPServer.server_bind`` resolves the listen host through DNS; that can
    block for a long time on some developer machines. Modules only need a port.
    """

    address_family = socket.AF_INET
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host or "localhost"
        self.server_port = port


class ModuleHttpServer:
    """Serves contracted health, metrics and announce on a TCP port.

    Optional `on_post` handles other POST paths (status, body) -> (status, content_type, body).
    Handlers run in threads. Keep builders fast; this process must not sit on
    the radio's real-time path.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        health: Callable[[], HealthReport],
        metrics: Metrics,
        announce: Callable[[], ModuleAnnounce],
        hang_health: Callable[[], bool] | None = None,
        status: Callable[[], ModuleStatus] | None = None,
        on_post: Callable[[str, bytes], tuple[int, str, bytes]] | None = None,
        on_get: Callable[[str], tuple[int, str, bytes] | None] | None = None,
        config_get: Callable[[], bytes] | None = None,
        config_post: Callable[[bytes], tuple[int, str, bytes]] | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._health = health
        self._metrics = metrics
        self._announce = announce
        self._hang_health = hang_health or (lambda: False)
        self._status = status
        self._on_post = on_post
        self._on_get = on_get
        self._config_get = config_get
        self._config_post = config_post
        self._ssl_context = ssl_context
        self._httpd: Optional[_ModuleHttpServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def bound_port(self) -> int:
        if self._httpd is None:
            raise RuntimeError("server is not started")
        return int(self._httpd.server_address[1])

    def start(self) -> None:
        if self._httpd is not None:
            return
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                path = urlparse(self.path).path
                if path == "/health":
                    if owner._hang_health():
                        threading.Event().wait(timeout=30.0)
                        return
                    body = owner._health().model_dump_json().encode("utf-8")
                    self._send(200, "application/json", body)
                    return
                if path == "/metrics":
                    body = owner._metrics.render().encode("utf-8")
                    self._send(200, "text/plain; version=0.0.4; charset=utf-8", body)
                    return
                if path == "/manifest":
                    body = owner._announce().model_dump_json().encode("utf-8")
                    self._send(200, "application/json", body)
                    return
                if path == "/status" and owner._status is not None:
                    body = owner._status().model_dump_json().encode("utf-8")
                    self._send(200, "application/json", body)
                    return
                if path == "/config" and owner._config_get is not None:
                    body = owner._config_get()
                    self._send(200, "application/json", body)
                    return
                if owner._on_get is not None:
                    extra = owner._on_get(path)
                    if extra is not None:
                        status, content_type, body = extra
                        self._send(status, content_type, body)
                        return
                self._send(404, "application/json", b'{"error":"not_found"}')

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path == "/config" and owner._config_post is not None:
                    length = int(self.headers.get("Content-Length") or "0")
                    if length <= 0 or length > MAX_BODY:
                        self._send(400, "application/json", b'{"error":"bad_body"}')
                        return
                    raw = self.rfile.read(length)
                    try:
                        status, content_type, body = owner._config_post(raw)
                    except Exception:  # noqa: BLE001
                        self._send(500, "application/json", b'{"error":"handler_failed"}')
                        return
                    self._send(status, content_type, body)
                    return
                if owner._on_post is None:
                    self._send(404, "application/json", b'{"error":"not_found"}')
                    return
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > MAX_BODY:
                    self._send(400, "application/json", b'{"error":"bad_body"}')
                    return
                raw = self.rfile.read(length)
                try:
                    status, content_type, body = owner._on_post(path, raw)
                except Exception:  # noqa: BLE001 - one bad client must not kill the server
                    self._send(500, "application/json", b'{"error":"handler_failed"}')
                    return
                self._send(status, content_type, body)

            def _send(self, status: int, content_type: str, body: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A003
                return

        self._httpd = _ModuleHttpServer((self.host, self.port), Handler)
        if self._ssl_context is not None:
            self._httpd.ssl_context = self._ssl_context
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="module-http", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 2.0) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout_s)
        self._httpd = None
        self._thread = None
