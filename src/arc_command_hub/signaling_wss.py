"""Lab WebSocket signaling adapter for ARC Command Hub (#591).

Architect READY (2026-12-17): ADR 0018 WSS JSON + ADR 0019 Bearer at upgrade.
No new transport ADR. Networked lab uses **WSS with certificate verification**.
Clear **WS** is opt-in, **loopback-only**, for automated tests with synthetic JWTs.

Wire payloads are **ARC Command protocol v0.1 JSON** (not site-to-site ARC1 framing).
Each connection owns a dedicated ``CommandHub`` (connection-scoped leases/principal).
Admission runs in ``process_request`` before the upgrade; ``terminate()`` keeps auth on.
Close clears that connection's leases; reconnect requires fresh admission + hello (no TX restore).
"""
from __future__ import annotations

import asyncio
import http
import ipaddress
import json
import logging
import secrets
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from websockets.asyncio.server import ServerConnection, serve

from .admission import WSSAdmissionGate
from .auth import AuthenticatedPrincipal, HubAuthState, LabJWTVerifier
from .config import HubSettings
from .hub import CommandHub
from .lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks
from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub.signaling")

DEFAULT_SIGNALING_PATH = "/signaling"
Transport = Literal["wss", "ws"]


def is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    if h in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def validate_signaling_bind(*, host: str, transport: Transport, clear_ws_opt_in: bool) -> None:
    """Enforce Architect bind rules: clear WS only when opt-in + loopback."""
    if transport == "ws":
        if not clear_ws_opt_in:
            raise ValueError("clear WS requires MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_CLEAR_WS=1")
        if not is_loopback_host(host):
            raise ValueError("clear WS is loopback-only (127.0.0.1 / ::1 / localhost)")


@dataclass
class _ConnectionBundle:
    session_id: str
    principal: AuthenticatedPrincipal
    hub: CommandHub


@dataclass
class LabSignalingServer:
    """Async lab signaling listener — one ``CommandHub`` per WebSocket connection."""

    settings: HubSettings
    host: str = "127.0.0.1"
    port: int = 9281
    path: str = DEFAULT_SIGNALING_PATH
    transport: Transport = "ws"
    clear_ws_opt_in: bool = False
    ssl_context: ssl.SSLContext | None = None
    hub_audience: str = LAB_AUDIENCE
    issuer: str | None = None
    _now: Callable[[], datetime] = field(default_factory=lambda: datetime.now(timezone.utc))
    # Shared revoke list across connections (principal/jti); leases stay per-hub.
    auth_state: HubAuthState = field(default_factory=HubAuthState)
    _gate: WSSAdmissionGate | None = field(default=None, init=False)
    _server: Any = field(default=None, init=False)
    _active: dict[str, _ConnectionBundle] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        validate_signaling_bind(
            host=self.host,
            transport=self.transport,
            clear_ws_opt_in=self.clear_ws_opt_in,
        )
        if self.transport == "wss" and self.ssl_context is None:
            raise ValueError("WSS requires ssl_context with certificate verification material")
        if self.transport == "ws" and self.ssl_context is not None:
            raise ValueError("clear WS must not set ssl_context")
        issuer = self.issuer or self.settings.oidc_issuer or LAB_ISSUER
        verifier = LabJWTVerifier(
            hub_audience=self.hub_audience,
            issuer=issuer,
            jwks_json=lab_jwks(),
        )
        self._gate = WSSAdmissionGate(
            verifier=verifier,
            auth_state=self.auth_state,
            _now=self._now,
        )

    @property
    def bound_port(self) -> int:
        if self._server is None:
            return self.port
        socks = getattr(self._server, "sockets", None) or []
        if not socks:
            return self.port
        return int(socks[0].getsockname()[1])

    def active_session_ids(self) -> list[str]:
        return list(self._active.keys())

    def hub_for_session(self, session_id: str) -> CommandHub | None:
        bundle = self._active.get(session_id)
        return bundle.hub if bundle else None

    def _make_hub(self) -> CommandHub:
        sites = MockSiteDirectory(self.settings.site_ids)
        sites.touch_all(0.0)
        return CommandHub(
            hub_id=self.settings.hub_id,
            sites=sites,
            oidc_issuer=self.issuer or self.settings.oidc_issuer or LAB_ISSUER,
            hub_audience=self.hub_audience,
            local_auth_enabled=self.settings.local_auth_enabled,
            auth_state=self.auth_state,
            _now=self._now,
            _monotonic=lambda: 0.0,
        )

    def _process_request(self, connection: ServerConnection, request: Any) -> Any:
        """ADR 0019: Bearer admission must succeed before the WebSocket upgrade."""
        assert self._gate is not None
        if request.path.split("?", 1)[0] != self.path:
            return connection.respond(http.HTTPStatus.NOT_FOUND, "not found\n")
        session_id = secrets.token_hex(16)
        principal, err = self._gate.admit_connection(
            request.headers.get("Authorization"),
            session_id=session_id,
            now=self._now(),
        )
        if err is not None or principal is None:
            code = err.code if err is not None else "auth.admission_required"
            return connection.respond(http.HTTPStatus.UNAUTHORIZED, f"{code}\n")
        connection.lab_session_id = session_id  # type: ignore[attr-defined]
        connection.lab_principal = principal  # type: ignore[attr-defined]
        return None

    async def _handler(self, websocket: ServerConnection) -> None:
        assert self._gate is not None
        session_id = getattr(websocket, "lab_session_id", None)
        principal = getattr(websocket, "lab_principal", None)
        if not isinstance(session_id, str) or principal is None:
            await websocket.close(code=1008, reason="admission required")
            return
        hub = self._make_hub()
        hub.admit_principal(principal)
        self._active[session_id] = _ConnectionBundle(session_id=session_id, principal=principal, hub=hub)
        _logger.info("signaling session admitted session_id=%s", session_id[:8])
        try:
            async for raw in websocket:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8")
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.send(
                        json.dumps(
                            {
                                "kind": "error",
                                "error": {
                                    "code": "signaling.invalid_json",
                                    "message": "Inbound frame must be ARC Command v0.1 JSON.",
                                    "retryable": False,
                                },
                            }
                        )
                    )
                    continue
                if not isinstance(payload, dict):
                    continue
                try:
                    # Auth stays enforced inside terminate() (admission + expiry/revoke).
                    replies = hub.terminate(payload)
                except Exception as exc:  # noqa: BLE001 — lab surface
                    _logger.warning("terminate failed: %s", exc)
                    await websocket.send(
                        json.dumps(
                            {
                                "kind": "error",
                                "error": {
                                    "code": "signaling.terminate_failed",
                                    "message": str(exc),
                                    "retryable": False,
                                },
                            }
                        )
                    )
                    continue
                for reply in replies:
                    await websocket.send(json.dumps(reply))
        finally:
            hub.clear_admission()
            self._active.pop(session_id, None)
            self._gate.disconnect(session_id)
            _logger.info("signaling session closed session_id=%s", session_id[:8])

    async def start(self) -> None:
        self._server = await serve(
            self._handler,
            self.host,
            self.port,
            process_request=self._process_request,
            ssl=self.ssl_context if self.transport == "wss" else None,
        )
        _logger.info(
            "lab signaling listening on %s://%s:%s%s (ARC Command v0.1 JSON)",
            self.transport,
            self.host,
            self.bound_port,
            self.path,
        )

    async def stop(self) -> None:
        # Close drops each handler's finally → clear_admission per connection.
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        self._server = None
        # Defensive: if any handler was mid-flight, ensure registry empty.
        for session_id, bundle in list(self._active.items()):
            bundle.hub.clear_admission()
            if self._gate is not None:
                self._gate.disconnect(session_id)
            self._active.pop(session_id, None)


def load_wss_ssl_context(*, certfile: str, keyfile: str, ca_certs: str | None = None) -> ssl.SSLContext:
    """Server SSLContext for networked lab WSS (clients verify via ca_certs / system trust)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=certfile, keyfile=keyfile)
    if ca_certs:
        ctx.load_verify_locations(cafile=ca_certs)
    return ctx


def run_signaling_thread(
    settings: HubSettings,
    *,
    host: str,
    port: int,
    path: str,
    transport: Transport,
    clear_ws_opt_in: bool,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[LabSignalingServer, Any]:
    """Start signaling on a background thread; returns (server, handle)."""
    import threading

    server = LabSignalingServer(
        settings=settings,
        host=host,
        port=port,
        path=path,
        transport=transport,
        clear_ws_opt_in=clear_ws_opt_in,
        ssl_context=ssl_context,
    )
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    error: list[BaseException] = []

    def _run() -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(server.start())
        except BaseException as exc:  # noqa: BLE001
            error.append(exc)
            ready.set()
            return
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=_run, name="arc-hub-lab-wss", daemon=True)
    thread.start()
    if not ready.wait(timeout=5.0):
        raise RuntimeError("lab signaling server failed to start")
    if error:
        raise RuntimeError(f"lab signaling server failed: {error[0]}") from error[0]
    return server, (loop, thread)


def stop_signaling_thread(server: LabSignalingServer, handle: Any) -> None:
    loop, thread = handle
    fut = asyncio.run_coroutine_threadsafe(server.stop(), loop)
    fut.result(timeout=5.0)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5.0)
