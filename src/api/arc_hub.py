"""Arc multi-peer UDP hub: one listen socket, N Noise sessions (#393).

Dialable peers share ``arc_listen_port``. Each peer has its own Noise XX/IK
state, ArcPeerSession, and outbound dest. RX mixes into one LinkAudio bus;
TX fans the same radio blocks to every session-ready peer.

Never owns GPIO/PTT. Docker SNAT: responders accept non-matching sources and
attribute post-handshake media to the configured peer (same as single transport).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from audio_io.patch import LinkAudio
from contracts.arc import ARC_MAGIC

from .arc_noise import (
    HandshakeState,
    fingerprint_hex,
    generate_site_key,
    parse_key_hex,
    public_key_bytes,
)
from .arc_peer import ArcPeerSession
from .arc_rate_limit import SlidingWindowLimiter
from .arc_relay import RELAY_MAGIC, RelayPacket, parse_relay_packet
from .supervise import LoopGuard

_logger = logging.getLogger("moreopenrepeater.arc")

PROLOGUE = b"arc/v1"
HANDSHAKE_RETRY_SECONDS = 2.0
WATCHDOG_SECONDS = 0.25
FRAME_SECONDS = 0.02
REGISTER_RETRY_SECONDS = 2.0


@dataclass
class ArcHubPeerSpec:
    """One dialable peer for the hub."""

    key: str
    host: str
    port: int
    session: ArcPeerSession = field(repr=False)
    peer_site_id: int = 0
    static_pubkey: str | bytes | None = None
    label: str = ""


class _Endpoint:
    """Per-peer Noise + send path on the shared UDP socket."""

    def __init__(
        self,
        spec: ArcHubPeerSpec,
        *,
        initiator: bool,
        local_static: bytes,
        noise_pattern: str,
        local_site_id: int,
        outbound_relay_host: str,
        outbound_relay_port: int,
    ) -> None:
        self.spec = spec
        self.peer = spec.session
        self.initiator = initiator
        self.noise_pattern = "ik" if noise_pattern == "ik" else "xx"
        self.local_site_id = int(local_site_id) & 0xFFFFFFFF
        self.peer_site_id = int(spec.peer_site_id) & 0xFFFFFFFF
        self.outbound_relay_host = (outbound_relay_host or "").strip()
        self.outbound_relay_port = int(outbound_relay_port or 0) & 0xFFFF
        self._local_static = local_static
        self._peer_static_pub = parse_key_hex(spec.static_pubkey)
        self.error: Optional[str] = None
        self._hs: Any = None
        self._send_cipher = None
        self._recv_cipher = None
        self._handshake_complete = False
        self._handshake_hash_hex: Optional[str] = None
        self._inbound_source_natted = False
        self._handshake_limiter = SlidingWindowLimiter(limit=10, window_seconds=60.0)

    @property
    def key(self) -> str:
        return self.spec.key

    @property
    def via_relay(self) -> bool:
        return (
            bool(self.outbound_relay_host)
            and self.outbound_relay_port > 0
            and self.peer_site_id > 0
        )

    @property
    def peer_addr(self) -> tuple[str, int]:
        if self.via_relay:
            return (self.outbound_relay_host, self.outbound_relay_port)
        return (self.spec.host, int(self.spec.port) & 0xFFFF)

    def matches_addr(self, host: str, port: int) -> bool:
        expected_host, expected_port = self.peer_addr
        if host != expected_host:
            return False
        # Via relay, all peers share the relay host:port; demux by ARCR site id.
        if self.via_relay:
            return True
        return int(port) == int(expected_port)

    def _new_handshake(self) -> HandshakeState:
        pattern = self.noise_pattern
        if pattern == "ik" and self.initiator and self._peer_static_pub is None:
            self.error = "arc_peer_static_pubkey required for Noise IK initiator"
            pattern = "xx"
        kwargs = {
            "static": self._local_static,
            "prologue": PROLOGUE,
            "remote_static": self._peer_static_pub,
            "pattern": pattern,
        }
        if self.initiator:
            return HandshakeState.for_initiator(**kwargs)
        return HandshakeState.for_responder(**kwargs)

    def prepare(self) -> None:
        self._hs = self._new_handshake()
        dest_host, dest_port = self.peer_addr
        self.peer.configure_peer(dest_host, dest_port)

    def reset_crypto(self) -> None:
        self.peer.reset()
        self._handshake_complete = False
        self._inbound_source_natted = False
        self._hs = self._new_handshake()
        self._send_cipher = None
        self._recv_cipher = None


class ArcUdpHub(asyncio.DatagramProtocol):
    """One UDP listen port serving N pairwise Arc sessions."""

    def __init__(
        self,
        peers: list[ArcHubPeerSpec],
        *,
        listen_host: str = "0.0.0.0",
        listen_port: int,
        initiator: bool = True,
        local_site_id: int = 0,
        outbound_relay_host: str = "",
        outbound_relay_port: int = 0,
        noise_pattern: str = "xx",
        local_static_key: bytes | str | None = None,
        shared_link: Optional[LinkAudio] = None,
        handshake_rate_limit: int = 10,
    ) -> None:
        if not peers:
            raise ValueError("ArcUdpHub requires at least one peer")
        self.listen_host = listen_host
        self.listen_port = int(listen_port) & 0xFFFF
        self.initiator = initiator
        self.local_site_id = int(local_site_id) & 0xFFFFFFFF
        self.outbound_relay_host = (outbound_relay_host or "").strip()
        self.outbound_relay_port = int(outbound_relay_port or 0) & 0xFFFF
        pattern = str(noise_pattern or "xx").strip().lower()
        self.noise_pattern = "ik" if pattern == "ik" else "xx"
        self._local_static = parse_key_hex(local_static_key) or generate_site_key()
        self._shared_link = shared_link
        self.error: Optional[str] = None
        self._transport: Optional[asyncio.DatagramTransport] = None
        self._tasks: list[asyncio.Task] = []
        self._handshake_limit = max(1, int(handshake_rate_limit or 10))
        self._endpoints: list[_Endpoint] = [
            _Endpoint(
                spec,
                initiator=initiator,
                local_static=self._local_static,
                noise_pattern=self.noise_pattern,
                local_site_id=self.local_site_id,
                outbound_relay_host=self.outbound_relay_host,
                outbound_relay_port=self.outbound_relay_port,
            )
            for spec in peers
        ]
        for ep in self._endpoints:
            ep._handshake_limiter = SlidingWindowLimiter(
                limit=self._handshake_limit, window_seconds=60.0
            )
        self._by_key = {ep.key: ep for ep in self._endpoints}

    @property
    def endpoints(self) -> list[_Endpoint]:
        return list(self._endpoints)

    def _endpoint_for_addr(self, host: str, port: int) -> Optional[_Endpoint]:
        for ep in self._endpoints:
            if ep.matches_addr(host, port):
                return ep
        return None

    def _endpoint_for_relay_site(self, from_site_id: int) -> Optional[_Endpoint]:
        for ep in self._endpoints:
            if ep.via_relay and ep.peer_site_id == from_site_id:
                return ep
        return None

    async def start(self) -> None:
        for ep in self._endpoints:
            ep.prepare()
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: self,
            local_addr=(self.listen_host, self.listen_port),
        )
        if any(ep.via_relay for ep in self._endpoints):
            self._send_register()
            self._tasks.append(asyncio.create_task(self._retry_register()))
        if self.initiator:
            for ep in self._endpoints:
                self._send_handshake_payload(ep, b"arc.session")
            self._tasks.append(asyncio.create_task(self._retry_msg1()))
        self._tasks.append(asyncio.create_task(self._watchdog()))
        self._tasks.append(asyncio.create_task(self._send_media()))
        _logger.info(
            "arc hub listening on %s:%s peers=%s (%s)",
            self.listen_host,
            self.listen_port,
            len(self._endpoints),
            "initiator" if self.initiator else "responder",
        )

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        for ep in self._endpoints:
            ep.peer.reset()
            ep._handshake_complete = False
            ep._inbound_source_natted = False
            ep._hs = None
            ep._send_cipher = None
            ep._recv_cipher = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        host, port = addr[0], int(addr[1])
        ep: Optional[_Endpoint] = None
        if data.startswith(RELAY_MAGIC):
            packet = parse_relay_packet(data)
            if packet is None:
                return
            ep = self._endpoint_for_relay_site(packet.from_site_id)
            if ep is None and packet.from_site_id == 0 and len(self._endpoints) == 1:
                ep = self._endpoints[0]
            if ep is None:
                return
            data = packet.payload
            if not data:
                return
        else:
            ep = self._endpoint_for_addr(host, port)
            if ep is None and not self.initiator and len(self._endpoints) == 1:
                # Single-peer responder + Docker SNAT (same as ArcUdpTransport).
                ep = self._endpoints[0]
                ep._inbound_source_natted = True
            elif ep is None and not self.initiator:
                # Multi-peer responder: first incomplete endpoint accepts SNAT once.
                for candidate in self._endpoints:
                    if not candidate._handshake_complete:
                        ep = candidate
                        ep._inbound_source_natted = True
                        break
            if ep is None:
                return

        if data.startswith(ARC_MAGIC):
            if ep._handshake_complete:
                src = ep.peer_addr if (ep.via_relay or ep._inbound_source_natted) else (host, port)
                ep.peer.handle_datagram(data, src)
            return
        if ep._handshake_complete:
            src = ep.peer_addr if (ep.via_relay or ep._inbound_source_natted) else (host, port)
            ep.peer.handle_signal_datagram(data, src)
            return
        if self.initiator and not ep.matches_addr(host, port) and not ep.via_relay:
            return
        if not ep._handshake_limiter.allow():
            ep.error = "rate.handshake"
            self.error = "rate.handshake"
            return
        try:
            self._on_handshake_datagram(ep, data)
        except Exception as exc:
            ep.error = str(exc)
            self.error = str(exc)
            _logger.warning("arc hub handshake failed peer=%s: %s", ep.key, exc)
            ep.reset_crypto()

    def error_received(self, exc: Exception) -> None:
        _logger.debug("arc hub udp: %r", exc)

    def _send_register(self) -> None:
        if self.local_site_id == 0 or not self.outbound_relay_host or self.outbound_relay_port <= 0:
            return
        self._send_raw(
            RelayPacket(self.local_site_id, 0, b"register").pack(),
            (self.outbound_relay_host, self.outbound_relay_port),
        )

    def _send_raw(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._transport is None:
            return
        self._transport.sendto(data, addr)

    def _sendto(self, ep: _Endpoint, data: bytes) -> None:
        if self._transport is None:
            return
        if ep.via_relay:
            if self.local_site_id == 0:
                return
            data = RelayPacket(self.local_site_id, ep.peer_site_id, data).pack()
        self._transport.sendto(data, ep.peer_addr)

    def _send_handshake_payload(self, ep: _Endpoint, payload: bytes) -> None:
        if ep._hs is None or ep._hs.is_complete():
            return
        self._sendto(ep, ep._hs.write_message(payload))

    def _on_handshake_datagram(self, ep: _Endpoint, data: bytes) -> None:
        if ep._hs is None or ep._handshake_complete:
            return
        ep._hs.read_message(data)
        if ep._hs.is_complete():
            self._finish_handshake(ep)
            return
        if ep.initiator:
            self._send_handshake_payload(ep, b"")
            if ep._hs.is_complete():
                self._finish_handshake(ep)
            return
        self._send_handshake_payload(ep, b"arc.ok")
        if ep._hs.is_complete():
            self._finish_handshake(ep)

    def _finish_handshake(self, ep: _Endpoint) -> None:
        assert ep._hs is not None
        ep._send_cipher, ep._recv_cipher = ep._hs.split()
        ep._handshake_complete = True
        try:
            ep._handshake_hash_hex = ep._hs.handshake_hash().hex()
        except Exception:
            ep._handshake_hash_hex = None
        ep.peer.set_recv_cipher(ep._recv_cipher)
        ep.peer.set_send_cipher(ep._send_cipher)
        if ep.peer_site_id > 0:
            ep.peer.peer_site_id = ep.peer_site_id
        ep.peer.set_noise_identity(
            pattern=ep._hs.pattern,
            local_fingerprint=ep._hs.local_fingerprint(),
            peer_pin_fingerprint=(
                fingerprint_hex(ep._peer_static_pub) if ep._peer_static_pub else None
            ),
            handshake_hash_hex=ep._handshake_hash_hex,
        )
        denied = ep.peer.check_deny()
        if denied:
            ep.error = denied
            self.error = denied
            ep._handshake_complete = False
            ep.reset_crypto()
            _logger.info("arc hub session denied peer=%s reason=%s", ep.key, denied)
            return
        ep.peer.mark_session_ready(True)
        ep.peer.maybe_emit_session_hello()
        ep.peer.maybe_emit_presence(online=True)
        ep.peer.maybe_emit_talkgroup_join()
        ep.error = None
        _logger.info(
            "arc hub noise %s complete peer=%s %s:%s fp=%s",
            ep._hs.pattern,
            ep.key,
            ep.spec.host,
            ep.spec.port,
            ep._hs.local_fingerprint(),
        )

    async def _retry_msg1(self) -> None:
        while True:
            await asyncio.sleep(HANDSHAKE_RETRY_SECONDS)
            if self._transport is None:
                return
            pending = [ep for ep in self._endpoints if not ep._handshake_complete]
            if not pending:
                return
            for ep in pending:
                ep._hs = ep._new_handshake()
                self._send_handshake_payload(ep, b"arc.session")

    async def _retry_register(self) -> None:
        while True:
            await asyncio.sleep(REGISTER_RETRY_SECONDS)
            if self._transport is None:
                return
            if all(ep._handshake_complete for ep in self._endpoints):
                return
            self._send_register()

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(WATCHDOG_SECONDS)
            for ep in self._endpoints:
                ep.peer.tick_unkey_watchdog()
                if ep.peer.disconnect_requested and ep._handshake_complete:
                    reason = ep.peer.status().get("deny_reason") or "disconnect"
                    ep.error = str(reason)
                    self.error = str(reason)
                    ep.peer.clear_disconnect_request()
                    ep.reset_crypto()
                    _logger.info("arc hub peer=%s torn down reason=%s", ep.key, reason)

    async def _send_media(self) -> None:
        loop = asyncio.get_running_loop()
        next_at = loop.time()
        guard = LoopGuard("Arc hub media sender", _logger)
        fanout = self._shared_link is not None and len(self._endpoints) > 1
        while True:
            try:
                radio = None
                if fanout and self._shared_link is not None:
                    radio = self._shared_link.take_radio()
                for ep in self._endpoints:
                    if not ep._handshake_complete:
                        continue
                    if fanout:
                        if radio is not None:
                            ep.peer.offer_radio(radio)
                        for datagram in ep.peer.drain_outbound_signals():
                            self._sendto(ep, datagram)
                        for datagram in ep.peer.drain_outbound(take_from_link=False):
                            self._sendto(ep, datagram)
                    else:
                        for datagram in ep.peer.drain_outbound_signals():
                            self._sendto(ep, datagram)
                        for datagram in ep.peer.drain_outbound():
                            self._sendto(ep, datagram)
            except Exception as error:  # noqa: BLE001
                guard.failed(error)
            else:
                guard.ok()
            next_at += FRAME_SECONDS
            await asyncio.sleep(max(0.0, next_at - loop.time()))

    def status(self) -> dict[str, Any]:
        local_pub = public_key_bytes(self._local_static)
        return {
            "listen": f"{self.listen_host}:{self.listen_port}",
            "peer_count": len(self._endpoints),
            "initiator": self.initiator,
            "noise_pattern": self.noise_pattern,
            "local_fingerprint": fingerprint_hex(local_pub),
            "local_site_id": self.local_site_id,
            "outbound_relay": (
                f"{self.outbound_relay_host}:{self.outbound_relay_port}"
                if self.outbound_relay_host and self.outbound_relay_port
                else None
            ),
            "handshake_complete": all(ep._handshake_complete for ep in self._endpoints),
            "ready_peers": sum(1 for ep in self._endpoints if ep._handshake_complete),
            "error": self.error,
            "peers": [
                {
                    "key": ep.key,
                    "label": ep.spec.label or None,
                    "peer": f"{ep.spec.host}:{ep.spec.port}",
                    "dest": f"{ep.peer_addr[0]}:{ep.peer_addr[1]}",
                    "via_relay": ep.via_relay,
                    "peer_site_id": ep.peer_site_id,
                    "handshake_complete": ep._handshake_complete,
                    "handshake_hash": ep._handshake_hash_hex,
                    "peer_pin_fingerprint": (
                        fingerprint_hex(ep._peer_static_pub) if ep._peer_static_pub else None
                    ),
                    "error": ep.error,
                }
                for ep in self._endpoints
            ],
        }
