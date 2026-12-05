"""Arc pinned-peer session → core via link_event only (ADR 0011 / #393).

Never owns GPIO/PTT. On media KEYUP/END (ARC1 flags) emits `RemoteKeyed` for
`LINK_ARC_NODE`; session up/down emits `LinkStateChanged`. Audio is not mixed
into LinkAudio yet — control path only.

Crypto: session readiness is explicit (Noise handshake completed, or a test
hook). Media datagrams are ignored until ready. Spike-grade Noise lives under
`spikes/`; production will swap a vetted library later.
"""
from __future__ import annotations

import logging
import time
from typing import Optional, Protocol

from controller.events import LinkStateChanged, RemoteKeyed
from contracts.arc import ArcMediaPacket, parse_media_packet

from .service import LINK_ARC_NODE

_logger = logging.getLogger("moreopenrepeater.arc")

# Drop a stuck key if media stops (same order of magnitude as DMR USRP).
UNKEY_TIMEOUT_SECONDS = 0.5


class _LinkEventSink(Protocol):
    def handle_link_event(self, event: object) -> None: ...


class ArcPeerSession:
    """One pinned peer's link + key state into the core."""

    def __init__(self, service: _LinkEventSink) -> None:
        self._service = service
        self.linked = False
        self.keyed = False
        self.session_ready = False
        self.peer_host = ""
        self.peer_port = 0
        self._last_media_at = 0.0

    def configure_peer(self, host: str, port: int) -> None:
        self.peer_host = (host or "").strip()
        self.peer_port = int(port or 0) & 0xFFFF

    def peer_configured(self) -> bool:
        return bool(self.peer_host) and self.peer_port > 0

    def mark_session_ready(self, ready: bool = True) -> None:
        """After Noise completes (or tests). Media is ignored until ready."""
        self.session_ready = ready
        if ready:
            self.set_linked(True)
        else:
            self.set_keyed(False)
            self.set_linked(False)

    def set_linked(self, linked: bool) -> None:
        if linked == self.linked:
            return
        if not linked and self.keyed:
            self.set_keyed(False)
        self.linked = linked
        self._service.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=linked))
        _logger.info("arc link %s", "up" if linked else "down")

    def set_keyed(self, keyed: bool) -> None:
        if keyed == self.keyed:
            return
        if keyed and not self.linked:
            self.set_linked(True)
        self.keyed = keyed
        self._service.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=keyed))
        _logger.info("arc %s", "keyed" if keyed else "unkeyed")

    def accept_source(self, host: str, port: int) -> bool:
        if not self.peer_configured():
            return False
        if host != self.peer_host:
            return False
        # Dialed peer should source from its listen port.
        return port == self.peer_port

    def handle_datagram(self, data: bytes, source: tuple[str, int]) -> Optional[ArcMediaPacket]:
        """Parse ARC1 media from the pinned peer; drive key from header flags."""
        if not self.session_ready:
            return None
        host, port = source
        if not self.accept_source(host, port):
            return None
        packet = parse_media_packet(data)
        if packet is None:
            return None
        self._last_media_at = time.monotonic()
        if packet.keyup:
            self.set_keyed(True)
        if packet.end or not packet.keyup:
            self.set_keyed(False)
        return packet

    def tick_unkey_watchdog(self, now: Optional[float] = None) -> None:
        """Unkey if media stops while keyed (path death must not stick PTT)."""
        if not self.keyed:
            return
        now = time.monotonic() if now is None else now
        if self._last_media_at and (now - self._last_media_at) >= UNKEY_TIMEOUT_SECONDS:
            self.set_keyed(False)

    def status(self) -> dict:
        return {
            "node_id": LINK_ARC_NODE,
            "linked": self.linked,
            "keyed": self.keyed,
            "session_ready": self.session_ready,
            "peer_host": self.peer_host,
            "peer_port": self.peer_port,
        }

    def reset(self) -> None:
        was_ready = self.session_ready or self.linked or self.keyed
        if was_ready:
            self.set_keyed(False)
            self.set_linked(False)
        self.session_ready = False
        self._last_media_at = 0.0
