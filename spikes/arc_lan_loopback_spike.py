"""Arc LAN loopback spike (ADR 0010 / #393) — simulated peers only.

Not part of the production path. Two UDP sockets on localhost exchange Arc
media frames and validate a session.hello → session.accept pair. No GPIO,
no PTT, no Opus encode (payload is opaque bytes).

    PYTHONPATH=src python3 spikes/arc_lan_loopback_spike.py

Exit 0 prints a short OK line. This does not prove RF safety — only that the
draft contracts round-trip on a loopback path.
"""
from __future__ import annotations

import socket

from contracts import new_id, utc_now
from contracts.arc import (
    ArcCodec,
    ArcMediaPacket,
    LinkConnect,
    MediaOffer,
    ServiceClass,
    SessionAccept,
    SessionHello,
    parse_arc_signal,
    parse_media_packet,
)


def _bind() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(1.0)
    return sock


def run() -> str:
    a, b = _bind(), _bind()
    addr_a, addr_b = a.getsockname(), b.getsockname()

    hello = SessionHello(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_a",
        to_site="site_b",
        service_class=ServiceClass.AMATEUR,
        site_id=1,
        media_offer=MediaOffer(codecs=["opus_nb", "lpcm16_8k"]),
    )
    accept = SessionAccept(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_b",
        to_site="site_a",
        service_class=ServiceClass.AMATEUR,
        request_id=hello.message_id,
        session_id=0x11,
        codec="opus_nb",
    )
    assert parse_arc_signal(hello.model_dump(mode="json")).method == "session.hello"
    assert parse_arc_signal(accept.model_dump(mode="json")).session_id == 0x11

    # GMRS voice connect must not validate (policy in the contract).
    try:
        LinkConnect(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            from_site="site_a",
            to_site="site_b",
            service_class=ServiceClass.GMRS,
        )
        raise AssertionError("GMRS LinkConnect should have failed")
    except Exception as exc:
        if "gmrs_wireline_forbidden" not in str(exc):
            raise

    frame = ArcMediaPacket(
        seq=1,
        session_id=accept.session_id,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.OPUS_NB,
        frame_ms=20,
        timestamp=0,
        payload=b"\x00" * 40,
        keyup=True,
    )
    a.sendto(frame.pack(), addr_b)
    data, _ = b.recvfrom(2048)
    got = parse_media_packet(data)
    if got is None or not got.keyup or got.session_id != accept.session_id:
        raise AssertionError(f"bad media round-trip: {got!r}")

    unkey = ArcMediaPacket(
        seq=2,
        session_id=accept.session_id,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.OPUS_NB,
        frame_ms=20,
        timestamp=160,
        payload=b"",
        keyup=False,
        end=True,
    )
    a.sendto(unkey.pack(), addr_b)
    data, _ = b.recvfrom(2048)
    got = parse_media_packet(data)
    if got is None or not got.end or got.keyup:
        raise AssertionError(f"bad unkey: {got!r}")

    a.close()
    b.close()
    return f"arc lan loopback ok ({addr_a[1]} ↔ {addr_b[1]}, session={accept.session_id:#x})"


if __name__ == "__main__":
    print(run())
