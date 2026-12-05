"""Self-hosted Arc outbound relay — ciphertext-only ARCR fanout (ADR 0011 / #393).

Peers dial out. The relay reads only the thin `ARCR` routing header and copies
the opaque payload. It never decrypts Arc media, Noise, or signaling, and it
never owns GPIO/PTT.

Wire-compatible with `spikes/arc_relay.py` for flags=0 (register + unicast).
Talkgroup fanout uses the reserved flags byte:

- `TG_JOIN` / `TG_LEAVE` — membership for `to_site_id` as talkgroup id
- `TG_FANOUT` — forward the same opaque packet to every TG member except sender
"""
from __future__ import annotations

import asyncio
import logging
import struct
from dataclasses import dataclass, field
from typing import Any, Optional

_logger = logging.getLogger("moreopenrepeater.arc")

RELAY_MAGIC = b"ARCR"
RELAY_HEADER = struct.Struct(">4sBBxIIH")  # magic, ver, flags, pad, from, to, len
RELAY_HEADER_SIZE = RELAY_HEADER.size
RELAY_VERSION = 1

FLAG_NONE = 0
FLAG_TG_JOIN = 1
FLAG_TG_LEAVE = 2
FLAG_TG_FANOUT = 3

MAX_PEERS = 64
MAX_TG_MEMBERS = 32


@dataclass(frozen=True)
class RelayPacket:
    from_site_id: int
    to_site_id: int
    payload: bytes
    flags: int = FLAG_NONE
    version: int = RELAY_VERSION

    def pack(self) -> bytes:
        if len(self.payload) > 0xFFFF:
            raise ValueError("relay payload too large")
        return (
            RELAY_HEADER.pack(
                RELAY_MAGIC,
                self.version & 0xFF,
                self.flags & 0xFF,
                self.from_site_id & 0xFFFFFFFF,
                self.to_site_id & 0xFFFFFFFF,
                len(self.payload) & 0xFFFF,
            )
            + self.payload
        )


def parse_relay_packet(data: bytes) -> Optional[RelayPacket]:
    if len(data) < RELAY_HEADER_SIZE:
        return None
    magic, version, flags, from_site, to_site, length = RELAY_HEADER.unpack_from(data)
    if magic != RELAY_MAGIC or version != RELAY_VERSION:
        return None
    payload = data[RELAY_HEADER_SIZE:]
    if len(payload) != length:
        return None
    return RelayPacket(
        from_site_id=from_site,
        to_site_id=to_site,
        payload=payload,
        flags=flags,
        version=version,
    )


@dataclass
class ArcRelayCore:
    """In-memory routing table + opaque forward (no asyncio)."""

    peers: dict[int, tuple[str, int]] = field(default_factory=dict)
    talkgroups: dict[int, set[int]] = field(default_factory=dict)
    forwarded: int = 0
    dropped: int = 0
    joins: int = 0

    def handle(self, data: bytes, addr: tuple[str, int]) -> list[tuple[bytes, tuple[str, int]]]:
        """Return datagrams to send: (packet_bytes, dest_addr). Never inspects payload."""
        packet = parse_relay_packet(data)
        if packet is None:
            self.dropped += 1
            return []
        self._learn(packet.from_site_id, addr)
        if packet.flags == FLAG_TG_JOIN:
            return self._join(packet)
        if packet.flags == FLAG_TG_LEAVE:
            return self._leave(packet)
        if packet.flags == FLAG_TG_FANOUT:
            return self._fanout(packet)
        if packet.to_site_id == 0:
            return []
        return self._unicast(packet)

    def _learn(self, site_id: int, addr: tuple[str, int]) -> None:
        if site_id in self.peers or len(self.peers) < MAX_PEERS:
            self.peers[site_id] = addr

    def _join(self, packet: RelayPacket) -> list[tuple[bytes, tuple[str, int]]]:
        tg = packet.to_site_id
        if tg == 0:
            self.dropped += 1
            return []
        members = self.talkgroups.setdefault(tg, set())
        if packet.from_site_id not in members and len(members) >= MAX_TG_MEMBERS:
            self.dropped += 1
            return []
        members.add(packet.from_site_id)
        self.joins += 1
        return []

    def _leave(self, packet: RelayPacket) -> list[tuple[bytes, tuple[str, int]]]:
        tg = packet.to_site_id
        members = self.talkgroups.get(tg)
        if members is not None:
            members.discard(packet.from_site_id)
            if not members:
                self.talkgroups.pop(tg, None)
        return []

    def _unicast(self, packet: RelayPacket) -> list[tuple[bytes, tuple[str, int]]]:
        dest = self.peers.get(packet.to_site_id)
        if dest is None:
            self.dropped += 1
            return []
        self.forwarded += 1
        return [(packet.pack(), dest)]

    def _fanout(self, packet: RelayPacket) -> list[tuple[bytes, tuple[str, int]]]:
        tg = packet.to_site_id
        members = self.talkgroups.get(tg) or set()
        out: list[tuple[bytes, tuple[str, int]]] = []
        packed = packet.pack()
        for site_id in members:
            if site_id == packet.from_site_id:
                continue
            dest = self.peers.get(site_id)
            if dest is None:
                self.dropped += 1
                continue
            out.append((packed, dest))
            self.forwarded += 1
        if not out:
            self.dropped += 1
        return out

    def status(self) -> dict[str, Any]:
        return {
            "peers": len(self.peers),
            "talkgroups": len(self.talkgroups),
            "forwarded": self.forwarded,
            "dropped": self.dropped,
            "joins": self.joins,
        }


class ArcRelayServer(asyncio.DatagramProtocol):
    """UDP listener that runs ArcRelayCore. Ciphertext-opaque; no PTT."""

    def __init__(self, *, listen_host: str = "0.0.0.0", listen_port: int) -> None:
        self.listen_host = listen_host
        self.listen_port = int(listen_port) & 0xFFFF
        self.core = ArcRelayCore()
        self.error: Optional[str] = None
        self._transport: Optional[asyncio.DatagramTransport] = None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: self,
            local_addr=(self.listen_host, self.listen_port),
        )
        sockname = self._transport.get_extra_info("sockname")
        if sockname:
            self.listen_port = int(sockname[1])
        _logger.info("arc relay listening on %s:%s", self.listen_host, self.listen_port)

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self._transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self._transport is None:
            return
        host, port = addr[0], int(addr[1])
        for packet, dest in self.core.handle(data, (host, port)):
            try:
                self._transport.sendto(packet, dest)
            except OSError:
                self.core.dropped += 1

    def error_received(self, exc: Exception) -> None:
        _logger.debug("arc relay udp: %r", exc)

    def status(self) -> dict[str, Any]:
        return {
            "listen": f"{self.listen_host}:{self.listen_port}",
            "running": self._transport is not None,
            "error": self.error,
            **self.core.status(),
        }
