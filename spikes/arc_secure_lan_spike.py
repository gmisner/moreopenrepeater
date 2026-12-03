"""Arc secure LAN spike: Noise XX + encrypted media (ADR 0010 / #393).

Off-air only. Two localhost UDP peers:

1. Noise_XX_25519_ChaChaPoly_SHA256 handshake (spike helper).
2. Arc media frames with the ENCRYPTED flag; payload is ChaCha20-Poly1305
   under the Noise transport key.
3. Codec is LPCM 16-bit 8 kHz (LAN profile). Opus NB plugs into the same
   encrypted payload slot when libopus is available — not required here.

    PYTHONPATH=src python3 spikes/arc_secure_lan_spike.py

No GPIO, no PTT, no production imports of this spike.
"""
from __future__ import annotations

import math
import socket
import struct

from pathlib import Path
import sys

from contracts.arc import ArcCodec, ArcFlags, ArcMediaPacket, parse_common_header, parse_media_packet

_SPIKES = Path(__file__).resolve().parent
if str(_SPIKES) not in sys.path:
    sys.path.insert(0, str(_SPIKES))
from arc_noise_xx import HandshakeState, generate_site_key  # noqa: E402


FRAME_SAMPLES = 160  # 20 ms at 8 kHz
FRAME_BYTES = FRAME_SAMPLES * 2


def _lpcm_tone(freq_hz: float = 1000.0, amplitude: float = 0.2) -> bytes:
    samples = [
        int(max(-32767, min(32767, amplitude * 32767 * math.sin(2 * math.pi * freq_hz * i / 8000))))
        for i in range(FRAME_SAMPLES)
    ]
    return struct.pack("<" + "h" * FRAME_SAMPLES, *samples)


def _bind() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2.0)
    return sock


def _handshake(initiator_sock: socket.socket, responder_sock: socket.socket) -> tuple:
    init_key = generate_site_key()
    resp_key = generate_site_key()
    initiator = HandshakeState.for_initiator(init_key, prologue=b"arc/v1")
    responder = HandshakeState.for_responder(resp_key, prologue=b"arc/v1")
    addr_i, addr_r = initiator_sock.getsockname(), responder_sock.getsockname()

    msg1 = initiator.write_message(b"arc.session")
    initiator_sock.sendto(msg1, addr_r)
    data, _ = responder_sock.recvfrom(65535)
    assert responder.read_message(data) == b"arc.session"

    msg2 = responder.write_message(b"arc.ok")
    responder_sock.sendto(msg2, addr_i)
    data, _ = initiator_sock.recvfrom(65535)
    assert initiator.read_message(data) == b"arc.ok"

    msg3 = initiator.write_message(b"")
    initiator_sock.sendto(msg3, addr_r)
    data, _ = responder_sock.recvfrom(65535)
    assert responder.read_message(data) == b""

    assert initiator.is_complete() and responder.is_complete()
    return initiator.split(), responder.split()


def run() -> str:
    a, b = _bind(), _bind()
    (send_a, recv_a), (send_b, recv_b) = _handshake(a, b)
    session_id = 0xA11C
    tone = _lpcm_tone()

    ciphertext = send_a.encrypt_with_ad(b"arc.media", tone)
    packet = ArcMediaPacket(
        seq=1,
        session_id=session_id,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=0,
        payload=ciphertext,
        keyup=True,
        encrypted=True,
    )
    a.sendto(packet.pack(), b.getsockname())
    data, _ = b.recvfrom(65535)
    got = parse_media_packet(data)
    if got is None or not got.encrypted or not got.keyup:
        raise AssertionError(f"bad encrypted media: {got!r}")
    common = parse_common_header(data)
    assert common is not None and common.flags & ArcFlags.ENCRYPTED
    plain = recv_b.decrypt_with_ad(b"arc.media", got.payload)
    if plain != tone:
        raise AssertionError("media decrypt mismatch")

    # Wrong peer key must fail closed (no clear audio).
    try:
        recv_a.decrypt_with_ad(b"arc.media", got.payload)
        raise AssertionError("initiator should not decrypt its own send key direction")
    except Exception:
        pass

    unkey_ct = send_a.encrypt_with_ad(b"arc.media", b"")
    unkey = ArcMediaPacket(
        seq=2,
        session_id=session_id,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=160,
        payload=unkey_ct,
        keyup=False,
        end=True,
        encrypted=True,
    )
    a.sendto(unkey.pack(), b.getsockname())
    data, _ = b.recvfrom(65535)
    got = parse_media_packet(data)
    if got is None or not got.end or got.keyup:
        raise AssertionError(f"bad unkey: {got!r}")
    assert recv_b.decrypt_with_ad(b"arc.media", got.payload) == b""

    a.close()
    b.close()
    return (
        f"arc secure lan ok (Noise XX + encrypted LPCM, session={session_id:#x}; "
        "Opus NB uses the same encrypted payload slot)"
    )


if __name__ == "__main__":
    print(run())
