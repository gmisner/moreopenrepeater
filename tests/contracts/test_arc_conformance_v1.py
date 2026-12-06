"""Arc conformance harness v1 (#393) — ARC-C-011…016."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_arc_c_011_noise_ik_round_trip():
    """ARC-C-011: Noise IK + AEAD media."""
    pytest.importorskip("noise")
    from api.arc_noise import HandshakeState, generate_site_key, public_key_bytes
    from api.arc_peer import MEDIA_AD

    key_a = generate_site_key()
    key_b = generate_site_key()
    init = HandshakeState.for_initiator(
        key_a, prologue=b"arc/v1", remote_static=public_key_bytes(key_b), pattern="ik"
    )
    resp = HandshakeState.for_responder(key_b, prologue=b"arc/v1", pattern="ik")
    resp.read_message(init.write_message(b""))
    init.read_message(resp.write_message(b""))
    assert init.is_complete() and resp.is_complete()
    send, _ = init.split()
    _, recv = resp.split()
    assert recv.decrypt_with_ad(MEDIA_AD, send.encrypt_with_ad(MEDIA_AD, b"c011")) == b"c011"


def test_arc_c_012_fingerprint_no_raw_key_in_status():
    """ARC-C-012: status exposes fingerprints, not raw static keys."""
    pytest.importorskip("noise")
    from api.arc_noise import fingerprint_hex, generate_site_key, public_key_bytes
    from api.arc_peer import ArcPeerSession

    class Sink:
        def handle_link_event(self, event: object) -> None:
            return None

    peer = ArcPeerSession(Sink())
    pub = public_key_bytes(generate_site_key())
    peer.set_noise_identity(
        pattern="xx",
        local_fingerprint=fingerprint_hex(pub),
        peer_pin_fingerprint=None,
        handshake_hash_hex="ab" * 32,
    )
    status = peer.status()
    assert status["local_fingerprint"] == fingerprint_hex(pub)
    assert "static_key" not in status
    assert pub.hex() not in str(status)


def test_arc_c_013_presence_announce_signal_plane():
    """ARC-C-013: presence.announce encrypts over arc.signal."""
    pytest.importorskip("noise")
    from api.arc_noise import HandshakeState, generate_site_key
    from api.arc_peer import SIGNAL_AD, ArcPeerSession

    class Sink:
        def handle_link_event(self, event: object) -> None:
            return None

    a = ArcPeerSession(Sink())
    b = ArcPeerSession(Sink())
    a.configure_identity(1)
    b.configure_identity(2)
    init = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), prologue=b"arc/v1")
    resp.read_message(init.write_message(b""))
    init.read_message(resp.write_message(b""))
    resp.read_message(init.write_message(b""))
    a_send, a_recv = init.split()
    b_send, b_recv = resp.split()
    a.set_send_cipher(a_send)
    a.set_recv_cipher(a_recv)
    b.set_send_cipher(b_send)
    b.set_recv_cipher(b_recv)
    a.configure_peer("127.0.0.1", 1)
    b.configure_peer("127.0.0.1", 1)
    a.mark_session_ready(True)
    b.mark_session_ready(True)
    assert a.maybe_emit_presence(online=True)
    datagram = a.drain_outbound_signals()[0]
    assert b.handle_signal_datagram(datagram, ("127.0.0.1", 1))
    assert b.status()["last_remote_presence"]["online"] is True


def test_arc_c_014_talkgroup_join_signal():
    """ARC-C-014: tg.join over signal plane."""
    pytest.importorskip("noise")
    from api.arc_noise import HandshakeState, generate_site_key
    from api.arc_peer import ArcPeerSession

    class Sink:
        def handle_link_event(self, event: object) -> None:
            return None

    a = ArcPeerSession(Sink())
    b = ArcPeerSession(Sink())
    a.configure_identity(1, talkgroup_id=7)
    init = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), prologue=b"arc/v1")
    resp.read_message(init.write_message(b""))
    init.read_message(resp.write_message(b""))
    resp.read_message(init.write_message(b""))
    a_send, _ = init.split()
    _, b_recv = resp.split()
    a.set_send_cipher(a_send)
    b.set_recv_cipher(b_recv)
    a.configure_peer("127.0.0.1", 1)
    b.configure_peer("127.0.0.1", 1)
    a.mark_session_ready(True)
    b.mark_session_ready(True)
    assert a.maybe_emit_talkgroup_join()
    assert b.handle_signal_datagram(a.drain_outbound_signals()[0], ("127.0.0.1", 1))
    assert b.status()["joined_talkgroup_id"] == 7


def test_arc_c_015_telemetry_report_signal_plane():
    """ARC-C-015: Meshtastic-shaped telemetry.report over signal plane."""
    pytest.importorskip("noise")
    from api.arc_noise import HandshakeState, generate_site_key
    from api.arc_peer import ArcPeerSession

    class Sink:
        def handle_link_event(self, event: object) -> None:
            return None

    a = ArcPeerSession(Sink())
    b = ArcPeerSession(Sink())
    init = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), prologue=b"arc/v1")
    resp.read_message(init.write_message(b""))
    init.read_message(resp.write_message(b""))
    resp.read_message(init.write_message(b""))
    a_send, _ = init.split()
    _, b_recv = resp.split()
    a.set_send_cipher(a_send)
    b.set_recv_cipher(b_recv)
    a.configure_peer("127.0.0.1", 9)
    b.configure_peer("127.0.0.1", 9)
    a.mark_session_ready(True)
    b.mark_session_ready(True)
    assert a.maybe_emit_meshtastic({"battery_level": 40, "status_text": "bench"}, interval_s=0.0)
    assert b.handle_signal_datagram(a.drain_outbound_signals()[0], ("127.0.0.1", 9))
    assert b.status()["last_remote_telemetry"]["status_text"] == "bench"


def test_arc_c_016_two_site_bench_script():
    """ARC-C-016: localhost two-site bench exits 0."""
    pytest.importorskip("noise")
    script = ROOT / "spikes" / "arc_two_site_bench.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--pattern", "xx", "--timeout", "8"],
        cwd=str(ROOT),
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "arc_two_site_bench ok" in proc.stdout
