"""Shared Arc ↔ USRP UDP lab bridge (#393 / ADR 0012 / 0013).

Used by AllStar/DMR/EchoLink gateway labs. Translate only — never GPIO/PTT.
Optional dedicated LinkAudio attach for production-style mixer wiring.
Config-driven auto-bind: empty endpoint strings keep lab UDP off (ADR 0013).
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from contracts.arc import ArcMediaPacket, parse_media_packet
from link.usrp import decode as decode_usrp

from .arc_allstar_translate import (
    TranslateState,
    arc_media_to_usrp,
    path_death as translate_path_death,
    usrp_to_arc_media,
)
from .arc_gateway_link import ArcGatewayLinkAudio


def parse_host_port(value: str) -> Optional[tuple[str, int]]:
    """Parse ``host:port``. Empty or invalid → None (lab stays unbound)."""
    text = (value or "").strip()
    if not text or ":" not in text:
        return None
    host, _, port_text = text.rpartition(":")
    host = host.strip() or "127.0.0.1"
    try:
        port = int(port_text)
    except ValueError:
        return None
    if port < 0 or port > 65535:
        return None
    return host, port


class _Face(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: Callable[[bytes, tuple[str, int]], None]) -> None:
        self._on_datagram = on_datagram
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_datagram(data, addr)

    def sendto(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.transport is not None:
            self.transport.sendto(data, addr)

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None


class UsrpTranslateLab:
    """Localhost Arc peer ↔ USRP node translate loop (no GPIO).

    When `attach_link_audio` is used, USRP (and Arc) voice also feeds a dedicated
    LinkAudio bus into the core mixer — never the shared Arc peer `set_arc` slot.
    """

    def __init__(self, link: Optional[ArcGatewayLinkAudio] = None) -> None:
        self._state = TranslateState()
        self._arc_face: Optional[_Face] = None
        self._usrp_face: Optional[_Face] = None
        self._arc_peer: Optional[tuple[str, int]] = None
        self._usrp_node: Optional[tuple[str, int]] = None
        self._running = False
        self._error: Optional[str] = None
        self._link = link

    @property
    def running(self) -> bool:
        return self._running

    @property
    def error(self) -> Optional[str]:
        return self._error

    @property
    def link(self) -> Optional[ArcGatewayLinkAudio]:
        return self._link

    def status_fields(self) -> dict[str, Any]:
        link = self._link
        link_audio = "detached"
        if link is not None and link.attached:
            link_audio = "attached"
        elif link is not None:
            link_audio = "dedicated"
        return {
            "wired": self._running,
            "running": self._running,
            "error": self._error,
            "arc_keyed": self._state.arc_keyed,
            "usrp_keyed": self._state.usrp_keyed,
            "link_audio": link_audio,
            "link_keyed": bool(link.keyed) if link is not None else False,
            "link_node_id": link.node_id if link is not None else None,
        }

    def attach_link_audio(self, link: ArcGatewayLinkAudio, service: Any, sample_rate: int) -> None:
        """Wire the dedicated bus into LiveAudio / RemoteKeyed (caller chooses slot)."""
        self._link = link
        link.attach(service, sample_rate)
        if self._running:
            self._start_link_sender()

    def detach_link_audio(self) -> None:
        if self._link is not None:
            self._link.detach()

    async def start(
        self,
        *,
        arc_listen: tuple[str, int] = ("127.0.0.1", 0),
        usrp_listen: tuple[str, int] = ("127.0.0.1", 0),
        arc_peer: tuple[str, int],
        usrp_node: tuple[str, int],
        session_id: int = 1,
        from_site_id: int = 1,
        talkgroup_id: int = 0,
    ) -> dict[str, Any]:
        if self._running:
            await self.stop()

        self._state = TranslateState(
            session_id=session_id & 0xFFFFFFFF,
            from_site_id=from_site_id & 0xFFFFFFFF,
            talkgroup_id=talkgroup_id & 0xFFFFFFFF,
        )
        self._arc_peer = arc_peer
        self._usrp_node = usrp_node
        self._error = None

        loop = asyncio.get_running_loop()
        arc_face = _Face(self._on_arc_datagram)
        usrp_face = _Face(self._on_usrp_datagram)
        try:
            await loop.create_datagram_endpoint(lambda: arc_face, local_addr=arc_listen)
            await loop.create_datagram_endpoint(lambda: usrp_face, local_addr=usrp_listen)
        except OSError as exc:
            arc_face.close()
            usrp_face.close()
            self._error = str(exc)
            raise

        self._arc_face = arc_face
        self._usrp_face = usrp_face
        self._running = True
        self._start_link_sender()
        return {
            "arc_listen": arc_face.transport.get_extra_info("sockname") if arc_face.transport else None,
            "usrp_listen": usrp_face.transport.get_extra_info("sockname") if usrp_face.transport else None,
        }

    def _start_link_sender(self) -> None:
        link = self._link
        if link is None or not link.attached:
            return

        def send_usrp(raw: bytes) -> None:
            if self._usrp_face is not None and self._usrp_node is not None:
                self._usrp_face.sendto(raw, self._usrp_node)

        link.start_sender(send_usrp)

    def _sync_link_key(self) -> None:
        link = self._link
        if link is None or not link.attached:
            return
        link.set_keyed(self._state.arc_keyed or self._state.usrp_keyed)

    def _on_arc_datagram(self, data: bytes, _addr: tuple[str, int]) -> None:
        media = parse_media_packet(data)
        if media is None or self._usrp_face is None or self._usrp_node is None:
            return
        out = arc_media_to_usrp(media, self._state)
        if out is not None:
            self._usrp_face.sendto(out, self._usrp_node)
        link = self._link
        if link is not None and link.attached and media.keyup and media.payload:
            link.offer_usrp_pcm(media.payload)
        self._sync_link_key()

    def _on_usrp_datagram(self, data: bytes, _addr: tuple[str, int]) -> None:
        packet = decode_usrp(data)
        if packet is None or self._arc_face is None or self._arc_peer is None:
            return
        media = usrp_to_arc_media(packet, self._state)
        if media is not None:
            self._arc_face.sendto(media.pack(), self._arc_peer)
        link = self._link
        if link is not None and link.attached and packet.keyup and packet.audio:
            link.offer_usrp_pcm(packet.audio)
        self._sync_link_key()

    def path_death(self) -> tuple[list[bytes], list[ArcMediaPacket]]:
        usrp_out, arc_out = translate_path_death(self._state)
        if self._running:
            if self._usrp_face is not None and self._usrp_node is not None:
                for raw in usrp_out:
                    self._usrp_face.sendto(raw, self._usrp_node)
            if self._arc_face is not None and self._arc_peer is not None:
                for media in arc_out:
                    self._arc_face.sendto(media.pack(), self._arc_peer)
        self._sync_link_key()
        return usrp_out, arc_out

    async def stop(self) -> None:
        if self._running:
            self.path_death()
        if self._link is not None:
            self._link.stop_sender()
            if self._link.keyed:
                self._link.set_keyed(False)
        if self._arc_face is not None:
            self._arc_face.close()
            self._arc_face = None
        if self._usrp_face is not None:
            self._usrp_face.close()
            self._usrp_face = None
        self._arc_peer = None
        self._usrp_node = None
        self._running = False
