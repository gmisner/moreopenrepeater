"""Arc spike: Opus (if libopus), CBOR signaling, outbound ciphertext relay.

Off-air only (#393 / ADR 0010).

    PYTHONPATH=src python3 spikes/arc_opus_cbor_relay_spike.py

Flow:
1. Two peers register outbound to a local relay (`ARCR` envelope).
2. Noise XX handshake bytes travel as opaque relay payloads.
3. Session signaling uses CBOR (`encode_arc_signal_cbor`).
4. Media uses Opus NB when libopus is loadable; otherwise LPCM in the same
   encrypted payload slot (still proves relay + AEAD + CBOR).

No GPIO, no PTT, no production module imports this spike.
"""
from __future__ import annotations

import math
import socket
import struct
import sys
from pathlib import Path

from contracts import new_id, utc_now
from contracts.arc import (
    ArcCodec,
    ArcMediaPacket,
    MediaOffer,
    ServiceClass,
    SessionAccept,
    SessionHello,
    decode_arc_signal_cbor,
    encode_arc_signal_cbor,
    parse_media_packet,
)

_SPIKES = Path(__file__).resolve().parent
if str(_SPIKES) not in sys.path:
    sys.path.insert(0, str(_SPIKES))
from arc_noise_xx import HandshakeState, generate_site_key  # noqa: E402
from arc_opus import FRAME_SAMPLES_8K_20MS, load_opus  # noqa: E402
from arc_relay import OutboundRelay, RelayPacket  # noqa: E402


def _tone() -> bytes:
    samples = [
        int(0.2 * 32767 * math.sin(2 * math.pi * 1000 * i / 8000))
        for i in range(FRAME_SAMPLES_8K_20MS)
    ]
    return struct.pack("<" + "h" * FRAME_SAMPLES_8K_20MS, *samples)


def _bind() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2.0)
    return sock


def _send_relay(sock: socket.socket, relay_addr, from_id: int, to_id: int, payload: bytes) -> None:
    sock.sendto(RelayPacket(from_site_id=from_id, to_site_id=to_id, payload=payload).pack(), relay_addr)


def _recv_relay(sock: socket.socket) -> bytes:
    from arc_relay import parse_relay_packet

    data, _ = sock.recvfrom(65535)
    packet = parse_relay_packet(data)
    if packet is None:
        raise AssertionError("expected ARCR packet")
    return packet.payload


def run() -> str:
    relay_sock = _bind()
    relay = OutboundRelay(sock=relay_sock)
    relay.start()
    relay_addr = relay_sock.getsockname()

    a, b = _bind(), _bind()
    site_a, site_b = 1, 2

    # Outbound register (to_site_id=0). Give the relay thread a moment to learn paths.
    _send_relay(a, relay_addr, site_a, 0, b"register")
    _send_relay(b, relay_addr, site_b, 0, b"register")
    import time

    for _ in range(50):
        if site_a in relay._peers and site_b in relay._peers:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("relay did not learn peer addresses")

    init = HandshakeState.for_initiator(generate_site_key(), b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), b"arc/v1")

    _send_relay(a, relay_addr, site_a, site_b, init.write_message(b"arc.session"))
    assert resp.read_message(_recv_relay(b)) == b"arc.session"
    _send_relay(b, relay_addr, site_b, site_a, resp.write_message(b"arc.ok"))
    assert init.read_message(_recv_relay(a)) == b"arc.ok"
    _send_relay(a, relay_addr, site_a, site_b, init.write_message(b""))
    assert resp.read_message(_recv_relay(b)) == b""
    send_a, recv_a = init.split()
    send_b, recv_b = resp.split()

    hello = SessionHello(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_a",
        to_site="site_b",
        service_class=ServiceClass.AMATEUR,
        site_id=site_a,
        media_offer=MediaOffer(codecs=["opus_nb", "lpcm16_8k"]),
    )
    hello_cbor = encode_arc_signal_cbor(hello)
    hello_ct = send_a.encrypt_with_ad(b"arc.signal", hello_cbor)
    _send_relay(a, relay_addr, site_a, site_b, hello_ct)
    hello_pt = recv_b.decrypt_with_ad(b"arc.signal", _recv_relay(b))
    hello_again = decode_arc_signal_cbor(hello_pt)
    assert hello_again.method == "session.hello"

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
        session_id=0xC0DE,
        codec="opus_nb",
    )
    # Prefer Opus when present; fall back to LPCM in the same slot.
    opus = load_opus()
    pcm = _tone()
    if opus is not None:
        codec = ArcCodec.OPUS_NB
        media_plain = opus.encode(pcm)
        codec_name = "opus_nb"
    else:
        codec = ArcCodec.LPCM16_8K
        media_plain = pcm
        codec_name = "lpcm16_8k"
        accept = accept.model_copy(update={"codec": "lpcm16_8k"})

    accept_ct = send_b.encrypt_with_ad(b"arc.signal", encode_arc_signal_cbor(accept))
    _send_relay(b, relay_addr, site_b, site_a, accept_ct)
    assert decode_arc_signal_cbor(recv_a.decrypt_with_ad(b"arc.signal", _recv_relay(a))).session_id == 0xC0DE

    media_ct = send_a.encrypt_with_ad(b"arc.media", media_plain)
    frame = ArcMediaPacket(
        seq=1,
        session_id=0xC0DE,
        from_site_id=site_a,
        talkgroup_id=0,
        codec=codec,
        frame_ms=20,
        timestamp=0,
        payload=media_ct,
        keyup=True,
        encrypted=True,
    )
    _send_relay(a, relay_addr, site_a, site_b, frame.pack())
    got = parse_media_packet(_recv_relay(b))
    assert got is not None and got.encrypted and got.keyup
    decoded_payload = recv_b.decrypt_with_ad(b"arc.media", got.payload)
    if opus is not None:
        roundtrip = opus.decode(decoded_payload)
        if len(roundtrip) != len(pcm):
            raise AssertionError("opus frame length mismatch")
        opus.close()
    elif decoded_payload != pcm:
        raise AssertionError("lpcm mismatch")

    # Relay must not be needed to understand ciphertext: zero plaintext media
    # was ever placed on the wire outside AEAD.
    if relay.forwarded < 5:
        raise AssertionError(f"expected relay forwards, got {relay.forwarded}")

    relay.stop()
    a.close()
    b.close()
    relay_sock.close()
    return (
        f"arc opus/cbor/relay ok (codec={codec_name}, forwarded={relay.forwarded}, "
        f"dropped={relay.dropped})"
    )


if __name__ == "__main__":
    print(run())
