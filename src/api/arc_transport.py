"""Arc UDP transport: Noise XX/IK + ARC1 media ingest (#393).

Binds `arc_listen_port`, dials the pinned peer (or an outbound ARCR relay),
completes Noise via `api.arc_noise` (`noiseprotocol`), then feeds ARC1
datagrams into `ArcPeerSession`.

Never owns GPIO/PTT. After handshake, passes send/recv ciphers to the peer
session so ENCRYPTED media can mix into LinkAudio and TX can encrypt outbound.
When `outbound_relay_*` is set, Noise/media bytes are wrapped in opaque ARCR
(ciphertext-only relay; ADR 0011).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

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


class ArcUdpTransport(asyncio.DatagramProtocol):
    """One pinned-peer UDP socket: Noise handshake then ARC1 media."""

    def __init__(
        self,
        peer: ArcPeerSession,
        *,
        # 0.0.0.0 so Tailscale / LAN peers can reach the socket (Arc stays off by default).
        listen_host: str = "0.0.0.0",
        listen_port: int,
        peer_host: str,
        peer_port: int,
        initiator: bool = True,
        local_site_id: int = 0,
        peer_site_id: int = 0,
        outbound_relay_host: str = "",
        outbound_relay_port: int = 0,
        noise_pattern: str = "xx",
        local_static_key: bytes | str | None = None,
        peer_static_pubkey: bytes | str | None = None,
        handshake_rate_limit: int = 10,
    ) -> None:
        self._peer = peer
        self.listen_host = listen_host
        self.listen_port = int(listen_port) & 0xFFFF
        self.peer_host = peer_host
        self.peer_port = int(peer_port) & 0xFFFF
        self.initiator = initiator
        self.local_site_id = int(local_site_id) & 0xFFFFFFFF
        self.peer_site_id = int(peer_site_id) & 0xFFFFFFFF
        self.outbound_relay_host = (outbound_relay_host or "").strip()
        self.outbound_relay_port = int(outbound_relay_port or 0) & 0xFFFF
        pattern = str(noise_pattern or "xx").strip().lower()
        self.noise_pattern = "ik" if pattern == "ik" else "xx"
        self._local_static = parse_key_hex(local_static_key) or generate_site_key()
        self._peer_static_pub = parse_key_hex(peer_static_pubkey)
        self.error: Optional[str] = None
        self._transport: Optional[asyncio.DatagramTransport] = None
        self._hs: Any = None
        self._send_cipher = None
        self._recv_cipher = None
        self._handshake_complete = False
        self._handshake_hash_hex: Optional[str] = None
        self._tasks: list[asyncio.Task] = []
        # When Docker publishes UDP, inbound sources may be SNAT'd. Remember that
        # so post-handshake media/signal is attributed to the configured peer.
        self._inbound_source_natted = False
        self._handshake_limiter = SlidingWindowLimiter(
            limit=max(1, int(handshake_rate_limit or 10)),
            window_seconds=60.0,
        )

    @property
    def via_relay(self) -> bool:
        return bool(self.outbound_relay_host) and self.outbound_relay_port > 0 and self.peer_site_id > 0

    @property
    def peer_addr(self) -> tuple[str, int]:
        if self.via_relay:
            return (self.outbound_relay_host, self.outbound_relay_port)
        return (self.peer_host, self.peer_port)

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

    async def start(self) -> None:
        self._hs = self._new_handshake()
        # Peer session accepts datagrams from the UDP source we talk to
        # (direct peer, or the outbound relay when via_relay).
        dest_host, dest_port = self.peer_addr
        self._peer.configure_peer(dest_host, dest_port)
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: self,
            local_addr=(self.listen_host, self.listen_port),
        )
        if self.via_relay:
            self._send_register()
            self._tasks.append(asyncio.create_task(self._retry_register()))
        if self.initiator:
            self._send_handshake_payload(b"arc.session")
            self._tasks.append(asyncio.create_task(self._retry_msg1()))
        self._tasks.append(asyncio.create_task(self._watchdog()))
        self._tasks.append(asyncio.create_task(self._send_media()))
        _logger.info(
            "arc udp listening on %s:%s dest %s:%s (%s%s)",
            self.listen_host,
            self.listen_port,
            dest_host,
            dest_port,
            "initiator" if self.initiator else "responder",
            ", via relay" if self.via_relay else "",
        )

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        self._tasks.clear()
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        self._peer.reset()
        self._handshake_complete = False
        self._inbound_source_natted = False
        self._hs = None
        self._send_cipher = None
        self._recv_cipher = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        host, port = addr[0], int(addr[1])
        if data.startswith(RELAY_MAGIC):
            packet = parse_relay_packet(data)
            if packet is None:
                return
            if self.via_relay and packet.from_site_id not in (0, self.peer_site_id):
                return
            data = packet.payload
            if not data:
                return
        if data.startswith(ARC_MAGIC):
            if self._handshake_complete:
                src = self.peer_addr if (self.via_relay or self._inbound_source_natted) else (host, port)
                self._peer.handle_datagram(data, src)
            return
        if self._handshake_complete:
            # Noise-wrapped CBOR signaling (telemetry); never ARC1 media.
            src = self.peer_addr if (self.via_relay or self._inbound_source_natted) else (host, port)
            self._peer.handle_signal_datagram(data, src)
            return
        expected_host, _expected_port = self.peer_addr
        # Initiators only accept from the pinned peer. Responders also accept
        # Docker-published UDP, which can SNAT the source away from the
        # Tailscale/LAN peer address; replies still go to configured peer_addr.
        if host != expected_host:
            if self.initiator:
                return
            self._inbound_source_natted = True
        if not self._handshake_limiter.allow():
            self.error = "rate.handshake"
            return
        try:
            self._on_handshake_datagram(data)
        except Exception as exc:
            self.error = str(exc)
            _logger.warning("arc handshake failed: %s", exc)
            self._peer.reset()
            self._handshake_complete = False
            self._hs = self._new_handshake()
            self._inbound_source_natted = False

    def error_received(self, exc: Exception) -> None:
        _logger.debug("arc udp: %r", exc)

    def _send_register(self) -> None:
        if not self.via_relay or self.local_site_id == 0:
            return
        self._send_raw(RelayPacket(self.local_site_id, 0, b"register").pack())

    def _send_raw(self, data: bytes) -> None:
        if self._transport is None:
            return
        self._transport.sendto(data, self.peer_addr)

    def _sendto(self, data: bytes) -> None:
        if self._transport is None:
            return
        if self.via_relay:
            if self.local_site_id == 0:
                return
            data = RelayPacket(self.local_site_id, self.peer_site_id, data).pack()
        self._transport.sendto(data, self.peer_addr)

    def _send_handshake_payload(self, payload: bytes) -> None:
        if self._hs is None or self._hs.is_complete():
            return
        self._sendto(self._hs.write_message(payload))

    def _on_handshake_datagram(self, data: bytes) -> None:
        if self._hs is None or self._handshake_complete:
            return
        self._hs.read_message(data)
        if self._hs.is_complete():
            self._finish_handshake()
            return
        if self.initiator:
            # XX: received msg2 → send msg3 → complete. IK finishes on msg2 read above.
            self._send_handshake_payload(b"")
            if self._hs.is_complete():
                self._finish_handshake()
            return
        # Responder received msg1 → send msg2.
        # IK completes after msg2 write; XX waits for msg3.
        self._send_handshake_payload(b"arc.ok")
        if self._hs.is_complete():
            self._finish_handshake()

    def _finish_handshake(self) -> None:
        assert self._hs is not None
        self._send_cipher, self._recv_cipher = self._hs.split()
        self._handshake_complete = True
        try:
            self._handshake_hash_hex = self._hs.handshake_hash().hex()
        except Exception:
            self._handshake_hash_hex = None
        self._peer.set_recv_cipher(self._recv_cipher)
        self._peer.set_send_cipher(self._send_cipher)
        if self.peer_site_id > 0:
            self._peer.peer_site_id = self.peer_site_id
        self._peer.set_noise_identity(
            pattern=self._hs.pattern,
            local_fingerprint=self._hs.local_fingerprint(),
            peer_pin_fingerprint=(
                fingerprint_hex(self._peer_static_pub) if self._peer_static_pub else None
            ),
            handshake_hash_hex=self._handshake_hash_hex,
        )
        denied = self._peer.check_deny()
        if denied:
            self.error = denied
            self._handshake_complete = False
            self._peer.reset()
            self._hs = self._new_handshake()
            _logger.info("arc session denied reason=%s peer=%s:%s", denied, self.peer_host, self.peer_port)
            return
        self._peer.mark_session_ready(True)
        self._peer.maybe_emit_session_hello()
        self._peer.maybe_emit_presence(online=True)
        self._peer.maybe_emit_talkgroup_join()
        self.error = None
        _logger.info(
            "arc noise %s handshake complete with %s:%s fp=%s",
            self._hs.pattern,
            self.peer_host,
            self.peer_port,
            self._hs.local_fingerprint(),
        )

    async def _retry_msg1(self) -> None:
        while not self._handshake_complete:
            await asyncio.sleep(HANDSHAKE_RETRY_SECONDS)
            if self._handshake_complete or self._transport is None:
                return
            self._hs = self._new_handshake()
            self._send_handshake_payload(b"arc.session")

    async def _retry_register(self) -> None:
        while not self._handshake_complete:
            await asyncio.sleep(REGISTER_RETRY_SECONDS)
            if self._handshake_complete or self._transport is None:
                return
            self._send_register()

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(WATCHDOG_SECONDS)
            self._peer.tick_unkey_watchdog()
            if self._peer.disconnect_requested and self._handshake_complete:
                reason = self._peer.status().get("deny_reason") or "disconnect"
                self.error = str(reason)
                self._peer.clear_disconnect_request()
                self._peer.reset()
                self._handshake_complete = False
                self._hs = self._new_handshake()
                self._inbound_source_natted = False
                _logger.info("arc session torn down reason=%s", reason)

    async def _send_media(self) -> None:
        """Every 20 ms, pack radio→peer ARC1 frames (Opus NB or LPCM)."""
        loop = asyncio.get_running_loop()
        next_at = loop.time()
        guard = LoopGuard("Arc media sender", _logger)
        while True:
            try:
                if self._handshake_complete:
                    for datagram in self._peer.drain_outbound_signals():
                        self._sendto(datagram)
                    for datagram in self._peer.drain_outbound():
                        self._sendto(datagram)
            except Exception as error:  # noqa: BLE001
                guard.failed(error)
            else:
                guard.ok()
            next_at += FRAME_SECONDS
            await asyncio.sleep(max(0.0, next_at - loop.time()))

    def status(self) -> dict[str, Any]:
        dest_host, dest_port = self.peer_addr
        local_pub = public_key_bytes(self._local_static)
        return {
            "listen": f"{self.listen_host}:{self.listen_port}",
            "peer": f"{self.peer_host}:{self.peer_port}",
            "dest": f"{dest_host}:{dest_port}",
            "via_relay": self.via_relay,
            "local_site_id": self.local_site_id,
            "peer_site_id": self.peer_site_id,
            "initiator": self.initiator,
            "noise_pattern": self.noise_pattern,
            "local_fingerprint": fingerprint_hex(local_pub),
            "peer_pin_fingerprint": (
                fingerprint_hex(self._peer_static_pub) if self._peer_static_pub else None
            ),
            "handshake_hash": self._handshake_hash_hex,
            "handshake_complete": self._handshake_complete,
            "error": self.error,
        }
