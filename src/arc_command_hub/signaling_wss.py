"""Lab WebSocket signaling adapter for ARC Command Hub (#591).

Architect READY + HOLD fixes (2026-12-17): ADR 0018 WSS JSON + ADR 0019 Bearer
at upgrade / idle revocation teardown. No new transport ADR.

- Networked lab: **WSS with certificate verification** + configured issuer/audience/file-backed JWKS.
- Clear **WS**: opt-in, loopback-only, synthetic JWTs (tests).
- Wire: **ARC Command protocol v0.1 JSON** (not site-to-site ARC1).
- Per-connection ``CommandHub``; close clears leases; reconnect = fresh admission.
- Idle revoke/expiry closes the socket and clears leases without waiting for traffic.
- Malformed frames: stable WebSocket close; logs are sanitized (no client secrets).
"""
from __future__ import annotations

import asyncio
import http
import ipaddress
import json
import logging
import secrets
import ssl
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from websockets.asyncio.server import ServerConnection, serve

from .admission import WSSAdmissionGate
from .auth import AuthenticatedPrincipal, HubAuthState, LabJWTVerifier, redact_bearer_for_log
from .config import HubSettings
from .hub import CommandHub
from .lab_tokens import LAB_AUDIENCE, LAB_ISSUER
from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub.signaling")

DEFAULT_SIGNALING_PATH = "/signaling"
Transport = Literal["wss", "ws"]
# Policy violation / auth loss — independent of inbound traffic (ADR 0019 §8).
_CLOSE_AUTH = 1008
# Unsupported / malformed payload — do not echo input.
_CLOSE_BAD_DATA = 1003
_IDLE_AUTH_POLL_S = 0.05
# Inbound v0.1 kinds the Hub scaffold may terminate (never log arbitrary client kind strings).
_KNOWN_INBOUND_KINDS = frozenset(
    {
        "client.hello",
        "directory.subscribe",
        "presence.client",
        "session.heartbeat",
        "media.negotiate",
        "tx.request",
        "tx.lease.renew",
        "tx.release",
    }
)


def _safe_kind_label(kind: object) -> str:
    if isinstance(kind, str) and kind in _KNOWN_INBOUND_KINDS:
        return kind
    return "unsupported"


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


def load_lab_jwks_json(*, jwks_path: str | None = None, jwks_json: dict[str, Any] | None = None) -> dict[str, Any]:
    if jwks_json is not None:
        return jwks_json
    if not jwks_path:
        raise ValueError("lab signaling requires jwks_json (tests) or configured JWKS path")
    path = Path(jwks_path)
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class _ConnectionBundle:
    session_id: str
    principal: AuthenticatedPrincipal
    hub: CommandHub
    websocket: ServerConnection | None = None
    close_task: asyncio.Task[None] | None = None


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
    # Tests may inject in-process JWKS; process listeners load a local JWKS file only
    # (no URL fetch on the socket event loop for this lab slice).
    jwks_json: dict[str, Any] | None = None
    jwks_path: str | None = None
    sites: MockSiteDirectory | None = None
    _now: Callable[[], datetime] = field(default_factory=lambda: datetime.now(timezone.utc))
    _monotonic: Callable[[], float] | None = None
    auth_state: HubAuthState = field(default_factory=HubAuthState)
    _gate: WSSAdmissionGate | None = field(default=None, init=False)
    _server: Any = field(default=None, init=False)
    _active: dict[str, _ConnectionBundle] = field(default_factory=dict, init=False)
    _loop: asyncio.AbstractEventLoop | None = field(default=None, init=False)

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
        audience = self.hub_audience or self.settings.signaling_audience or LAB_AUDIENCE
        self.hub_audience = audience
        self.issuer = issuer
        jwks_path = self.jwks_path or self.settings.signaling_jwks_path
        if self.jwks_json is None and not jwks_path:
            raise ValueError(
                "lab signaling needs MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH "
                "(file-backed JWKS only for this lab slice), or an in-process jwks_json for tests"
            )
        verifier_kwargs: dict[str, Any] = {
            "hub_audience": audience,
            "issuer": issuer,
        }
        if self.jwks_json is not None:
            verifier_kwargs["jwks_json"] = self.jwks_json
        else:
            verifier_kwargs["jwks_json"] = load_lab_jwks_json(jwks_path=jwks_path)
        verifier = LabJWTVerifier(**verifier_kwargs)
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
        mono = self._monotonic or time.monotonic
        sites = self.sites
        if sites is None:
            sites = MockSiteDirectory(self.settings.site_ids)
            sites.touch_all(mono())
        return CommandHub(
            hub_id=self.settings.hub_id,
            sites=sites,
            oidc_issuer=self.issuer,
            hub_audience=self.hub_audience,
            local_auth_enabled=self.settings.local_auth_enabled,
            auth_state=self.auth_state,
            _now=self._now,
            _monotonic=mono,
        )

    def _auth_loss_code(self, principal: AuthenticatedPrincipal) -> str | None:
        now = self._now()
        if principal.expires_at <= now:
            return "auth.token_expired"
        if self.auth_state.is_revoked(principal):
            return "auth.revoked"
        return None

    def _clear_bundle(self, session_id: str) -> None:
        bundle = self._active.pop(session_id, None)
        if bundle is None:
            return
        bundle.hub.clear_admission()
        if self._gate is not None:
            self._gate.disconnect(session_id)

    async def _close_bundle(self, session_id: str, *, code: int, reason: str) -> None:
        bundle = self._active.get(session_id)
        if bundle is None:
            return
        ws = bundle.websocket
        self._clear_bundle(session_id)
        if ws is not None:
            try:
                await ws.close(code=code, reason=reason[:120])
            except Exception:  # noqa: BLE001 — already tearing down
                _logger.info("signaling close after auth loss session_id=%s", session_id[:8])

    def revoke_principal_and_teardown(self, issuer: str, subject: str) -> None:
        """ADR 0019 §8: revoke then close matching idle sockets without waiting for frames."""
        self.auth_state.revoke_principal(issuer, subject)
        if self._loop is None:
            return
        coro = self._teardown_matching(issuer, subject, reason="auth.revoked")
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            self._loop.create_task(coro)
        else:
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def revoke_principal_and_teardown_async(self, issuer: str, subject: str) -> None:
        self.auth_state.revoke_principal(issuer, subject)
        await self._teardown_matching(issuer, subject, reason="auth.revoked")

    async def _teardown_matching(self, issuer: str, subject: str, *, reason: str) -> None:
        targets = [
            sid
            for sid, bundle in list(self._active.items())
            if bundle.principal.issuer == issuer and bundle.principal.subject == subject
        ]
        for sid in targets:
            await self._close_bundle(sid, code=_CLOSE_AUTH, reason=reason)

    def _process_request(self, connection: ServerConnection, request: Any) -> Any:
        """ADR 0019: Bearer admission must succeed before the WebSocket upgrade."""
        assert self._gate is not None
        if request.path.split("?", 1)[0] != self.path:
            return connection.respond(http.HTTPStatus.NOT_FOUND, "not found\n")
        auth_header = request.headers.get("Authorization")
        _logger.info(
            "signaling upgrade path=%s auth=%s",
            self.path,
            redact_bearer_for_log(auth_header),
        )
        session_id = secrets.token_hex(16)
        principal, err = self._gate.admit_connection(
            auth_header,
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
            await websocket.close(code=_CLOSE_AUTH, reason="admission required")
            return
        hub = self._make_hub()
        hub.admit_principal(principal)
        bundle = _ConnectionBundle(
            session_id=session_id,
            principal=principal,
            hub=hub,
            websocket=websocket,
        )
        self._active[session_id] = bundle
        _logger.info("signaling session admitted session_id=%s", session_id[:8])
        try:
            while True:
                loss = self._auth_loss_code(principal)
                if loss is not None:
                    await self._close_bundle(session_id, code=_CLOSE_AUTH, reason=loss)
                    return
                try:
                    raw = await asyncio.wait_for(websocket.recv(), timeout=_IDLE_AUTH_POLL_S)
                except asyncio.TimeoutError:
                    continue
                except Exception:  # noqa: BLE001 — peer closed
                    return
                if isinstance(raw, bytes):
                    try:
                        raw = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        _logger.info("signaling bad frame encoding session_id=%s", session_id[:8])
                        await self._close_bundle(session_id, code=_CLOSE_BAD_DATA, reason="invalid frame")
                        return
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    _logger.info("signaling malformed JSON session_id=%s", session_id[:8])
                    await self._close_bundle(session_id, code=_CLOSE_BAD_DATA, reason="invalid json")
                    return
                if not isinstance(payload, dict):
                    _logger.info("signaling non-object frame session_id=%s", session_id[:8])
                    await self._close_bundle(session_id, code=_CLOSE_BAD_DATA, reason="invalid frame")
                    return
                try:
                    replies = hub.terminate(payload)
                except Exception:  # noqa: BLE001 — never echo client input / secrets
                    _logger.info(
                        "signaling terminate rejected session_id=%s kind=%s",
                        session_id[:8],
                        _safe_kind_label(payload.get("kind")),
                    )
                    await self._close_bundle(session_id, code=_CLOSE_BAD_DATA, reason="unsupported message")
                    return
                for reply in replies:
                    await websocket.send(json.dumps(reply))
        finally:
            if session_id in self._active:
                self._clear_bundle(session_id)
            _logger.info("signaling session closed session_id=%s", session_id[:8])

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._server = await serve(
            self._handler,
            self.host,
            self.port,
            process_request=self._process_request,
            ssl=self.ssl_context if self.transport == "wss" else None,
        )
        _logger.info(
            "lab signaling listening on %s://%s:%s%s issuer=%s audience=%s",
            self.transport,
            self.host,
            self.bound_port,
            self.path,
            self.issuer,
            self.hub_audience,
        )

    async def stop(self) -> None:
        if self._server is None:
            return
        for session_id in list(self._active.keys()):
            await self._close_bundle(session_id, code=1001, reason="hub shutdown")
        self._server.close()
        await self._server.wait_closed()
        self._server = None
        self._loop = None


def load_wss_ssl_context(*, certfile: str, keyfile: str, ca_certs: str | None = None) -> ssl.SSLContext:
    """Server SSLContext for networked lab WSS (clients verify via ca_certs / system trust)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=certfile, keyfile=keyfile)
    if ca_certs:
        ctx.load_verify_locations(cafile=ca_certs)
    return ctx


def client_wss_ssl_context(*, ca_certs: str) -> ssl.SSLContext:
    """Client context that verifies the lab Hub certificate (hostname check on)."""
    ctx = ssl.create_default_context(cafile=ca_certs)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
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
    jwks_json: dict[str, Any] | None = None,
    sites: MockSiteDirectory | None = None,
    monotonic: Callable[[], float] | None = None,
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
        hub_audience=settings.signaling_audience or LAB_AUDIENCE,
        issuer=settings.oidc_issuer or LAB_ISSUER,
        jwks_json=jwks_json,
        jwks_path=settings.signaling_jwks_path,
        sites=sites,
        _monotonic=monotonic,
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
