"""Outbound Arc relay envelope — ciphertext-only forwarding (spike).

Peers dial out to the relay. The relay reads only the thin `ARCR` routing
header and copies the opaque payload to the last known address for
`to_site_id`. It never decrypts Arc media or Noise messages.
"""
from __future__ import annotations

import struct
import threading
from dataclasses import dataclass, field
from typing import Optional

RELAY_MAGIC = b"ARCR"
RELAY_HEADER = struct.Struct(">4sBBxIIH")  # magic, ver, reserved, from, to, len
RELAY_HEADER_SIZE = RELAY_HEADER.size


@dataclass(frozen=True)
class RelayPacket:
    from_site_id: int
    to_site_id: int
    payload: bytes
    version: int = 1

    def pack(self) -> bytes:
        if len(self.payload) > 0xFFFF:
            raise ValueError("relay payload too large")
        return (
            RELAY_HEADER.pack(
                RELAY_MAGIC,
                self.version & 0xFF,
                0,
                self.from_site_id & 0xFFFFFFFF,
                self.to_site_id & 0xFFFFFFFF,
                len(self.payload) & 0xFFFF,
            )
            + self.payload
        )


def parse_relay_packet(data: bytes) -> Optional[RelayPacket]:
    if len(data) < RELAY_HEADER_SIZE:
        return None
    magic, version, _reserved, from_site, to_site, length = RELAY_HEADER.unpack_from(data)
    if magic != RELAY_MAGIC or version != 1:
        return None
    payload = data[RELAY_HEADER_SIZE:]
    if len(payload) != length:
        return None
    return RelayPacket(from_site_id=from_site, to_site_id=to_site, payload=payload, version=version)


@dataclass
class OutboundRelay:
    """In-process UDP relay for the spike (one thread)."""

    sock: object
    _peers: dict[int, tuple] = field(default_factory=dict)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: Optional[threading.Thread] = None
    forwarded: int = 0
    dropped: int = 0

    def start(self) -> None:
        self.sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._loop, name="arc-relay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def handle(self, data: bytes, addr: tuple) -> None:
        packet = parse_relay_packet(data)
        if packet is None:
            self.dropped += 1
            return
        # Registration / path learning: remember the sender.
        self._peers[packet.from_site_id] = addr
        if packet.to_site_id == 0:
            # Register-only (empty or hello payload).
            return
        dest = self._peers.get(packet.to_site_id)
        if dest is None:
            self.dropped += 1
            return
        # Forward opaque payload; never inspect payload bytes.
        try:
            self.sock.sendto(packet.pack(), dest)
            self.forwarded += 1
        except OSError:
            self.dropped += 1

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except TimeoutError:
                continue
            except OSError:
                break
            self.handle(data, addr)
