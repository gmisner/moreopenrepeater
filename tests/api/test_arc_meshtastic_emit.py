"""Meshtastic phase 3: rate-limited telemetry.report over Noise signaling."""
from __future__ import annotations

import pytest

pytest.importorskip("noise")

from api.arc_noise import HandshakeState, generate_site_key
from api.arc_peer import SIGNAL_AD, ArcPeerSession
from contracts.arc import decode_arc_signal_cbor


class _Sink:
    def handle_link_event(self, event) -> None:
        pass


def _handshaken_peers() -> tuple[ArcPeerSession, ArcPeerSession, tuple[str, int], tuple[str, int]]:
    a, b = ArcPeerSession(_Sink()), ArcPeerSession(_Sink())
    addr_a, addr_b = ("127.0.0.1", 46111), ("127.0.0.1", 46112)
    a.configure_peer(*addr_b)
    b.configure_peer(*addr_a)
    a.configure_identity(10)
    b.configure_identity(20)

    init = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), prologue=b"arc/v1")
    resp.read_message(init.write_message(b"arc.session"))
    init.read_message(resp.write_message(b"arc.ok"))
    resp.read_message(init.write_message(b""))
    a_send, a_recv = init.split()
    b_send, b_recv = resp.split()
    a.set_send_cipher(a_send)
    a.set_recv_cipher(a_recv)
    b.set_send_cipher(b_send)
    b.set_recv_cipher(b_recv)
    a.mark_session_ready(True)
    b.mark_session_ready(True)
    return a, b, addr_a, addr_b


def test_emit_meshtastic_queues_encrypted_telemetry_report():
    a, b, addr_a, _addr_b = _handshaken_peers()
    assert a.maybe_emit_meshtastic(
        {"battery_level": 77, "voltage": 4.0, "status_text": "shed", "latitude": 41.7, "longitude": -72.7},
        peer_site_id=20,
        interval_s=0.0,
    )
    frames = a.drain_outbound_signals()
    assert len(frames) == 1
    assert b.handle_signal_datagram(frames[0], addr_a) is True
    remote = b.status()["last_remote_telemetry"]
    assert remote is not None
    assert remote["status_text"] == "shed"
    assert remote["latitude"] == 41.7
    names = {r["name"]: r["value"] for r in remote["readings"]}
    assert names["battery_pct"] == 77.0


def test_emit_rate_limit_and_requires_session():
    peer = ArcPeerSession(_Sink())
    peer.configure_peer("127.0.0.1", 9)
    assert peer.maybe_emit_meshtastic({"battery_level": 1}, interval_s=0.0) is False

    a, _b, _addr_a, _addr_b = _handshaken_peers()
    assert a.maybe_emit_meshtastic({"battery_level": 1}, interval_s=60.0) is True
    assert a.maybe_emit_meshtastic({"battery_level": 2}, interval_s=60.0) is False
    assert a.status()["telemetry_emitted"] == 1


def test_signal_round_trip_decodes_cbor_method():
    a, b, _addr_a, _addr_b = _handshaken_peers()
    a.maybe_emit_meshtastic({"battery_level": 10, "status_text": "x"}, peer_site_id=20, interval_s=0.0)
    frame = a.drain_outbound_signals()[0]
    plain = b._recv_cipher.decrypt_with_ad(SIGNAL_AD, frame)
    message = decode_arc_signal_cbor(plain)
    assert message.method == "telemetry.report"
