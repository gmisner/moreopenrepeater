"""Arc UDP transport: spike-grade Noise XX + ARC1 media ingest (#393).

Binds `arc_listen_port`, dials the pinned peer, completes Noise_XX (spike
helper under `spikes/arc_noise_xx.py` — not production crypto), then feeds
ARC1 datagrams into `ArcPeerSession` so KEYUP reaches the core via link_event.

Never owns GPIO/PTT. After handshake, passes send/recv ciphers to the peer
session so ENCRYPTED media can mix into LinkAudio and TX can encrypt outbound.
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Optional

from contracts.arc import ARC_MAGIC

from .arc_peer import ArcPeerSession
from .supervise import LoopGuard

_logger = logging.getLogger("moreopenrepeater.arc")

ROOT = Path(__file__).resolve().parents[2]
PROLOGUE = b"arc/v1"
HANDSHAKE_RETRY_SECONDS = 2.0
WATCHDOG_SECONDS = 0.25
FRAME_SECONDS = 0.02


def _load_noise():
    path = ROOT / "spikes" / "arc_noise_xx.py"
    mod_name = "arc_noise_xx"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Arc Noise spike helper missing")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


class ArcUdpTransport(asyncio.DatagramProtocol):
    """One pinned-peer UDP socket: Noise handshake then ARC1 media."""

    def __init__(
        self,
        peer: ArcPeerSession,
        *,
        listen_host: str = "127.0.0.1",
        listen_port: int,
        peer_host: str,
        peer_port: int,
        initiator: bool = True,
    ) -> None:
        self._peer = peer
        self.listen_host = listen_host
        self.listen_port = int(listen_port) & 0xFFFF
        self.peer_host = peer_host
        self.peer_port = int(peer_port) & 0xFFFF
        self.initiator = initiator
        self.error: Optional[str] = None
        self._transport: Optional[asyncio.DatagramTransport] = None
        self._hs: Any = None
        self._send_cipher = None
        self._recv_cipher = None
        self._handshake_complete = False
        self._tasks: list[asyncio.Task] = []

    @property
    def peer_addr(self) -> tuple[str, int]:
        return (self.peer_host, self.peer_port)

    def _new_handshake(self) -> Any:
        noise = _load_noise()
        static = noise.generate_site_key()
        if self.initiator:
            return noise.HandshakeState.for_initiator(static, prologue=PROLOGUE)
        return noise.HandshakeState.for_responder(static, prologue=PROLOGUE)

    async def start(self) -> None:
        self._hs = self._new_handshake()
        self._peer.configure_peer(self.peer_host, self.peer_port)
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: self,
            local_addr=(self.listen_host, self.listen_port),
        )
        if self.initiator:
            self._send_handshake_payload(b"arc.session")
            self._tasks.append(asyncio.create_task(self._retry_msg1()))
        self._tasks.append(asyncio.create_task(self._watchdog()))
        self._tasks.append(asyncio.create_task(self._send_media()))
        _logger.info(
            "arc udp listening on %s:%s peer %s:%s (%s)",
            self.listen_host,
            self.listen_port,
            self.peer_host,
            self.peer_port,
            "initiator" if self.initiator else "responder",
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
        self._hs = None
        self._send_cipher = None
        self._recv_cipher = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        host, port = addr[0], int(addr[1])
        if data.startswith(ARC_MAGIC):
            if self._handshake_complete:
                self._peer.handle_datagram(data, (host, port))
            return
        if host != self.peer_host:
            return
        try:
            self._on_handshake_datagram(data)
        except Exception as exc:
            self.error = str(exc)
            _logger.warning("arc handshake failed: %s", exc)
            self._peer.reset()
            self._handshake_complete = False
            self._hs = self._new_handshake()

    def error_received(self, exc: Exception) -> None:
        _logger.debug("arc udp: %r", exc)

    def _sendto(self, data: bytes) -> None:
        if self._transport is None:
            return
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
            # Received msg2 → send msg3 → complete.
            self._send_handshake_payload(b"")
            if self._hs.is_complete():
                self._finish_handshake()
            return
        # Responder received msg1 → send msg2; wait for msg3.
        self._send_handshake_payload(b"arc.ok")

    def _finish_handshake(self) -> None:
        assert self._hs is not None
        self._send_cipher, self._recv_cipher = self._hs.split()
        self._handshake_complete = True
        self._peer.set_recv_cipher(self._recv_cipher)
        self._peer.set_send_cipher(self._send_cipher)
        self._peer.mark_session_ready(True)
        self.error = None
        _logger.info("arc noise handshake complete with %s:%s", self.peer_host, self.peer_port)

    async def _retry_msg1(self) -> None:
        while not self._handshake_complete:
            await asyncio.sleep(HANDSHAKE_RETRY_SECONDS)
            if self._handshake_complete or self._transport is None:
                return
            self._hs = self._new_handshake()
            self._send_handshake_payload(b"arc.session")

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(WATCHDOG_SECONDS)
            self._peer.tick_unkey_watchdog()

    async def _send_media(self) -> None:
        """Every 20 ms, pack radio→peer ARC1 frames (Opus NB or LPCM)."""
        loop = asyncio.get_running_loop()
        next_at = loop.time()
        guard = LoopGuard("Arc media sender", _logger)
        while True:
            try:
                if self._handshake_complete:
                    for datagram in self._peer.drain_outbound():
                        self._sendto(datagram)
            except Exception as error:  # noqa: BLE001
                guard.failed(error)
            else:
                guard.ok()
            next_at += FRAME_SECONDS
            await asyncio.sleep(max(0.0, next_at - loop.time()))

    def status(self) -> dict[str, Any]:
        return {
            "listen": f"{self.listen_host}:{self.listen_port}",
            "peer": f"{self.peer_host}:{self.peer_port}",
            "initiator": self.initiator,
            "handshake_complete": self._handshake_complete,
            "error": self.error,
        }
