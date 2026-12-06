"""Arc Noise IK + fingerprint helpers (#393)."""
from __future__ import annotations

import pytest

pytest.importorskip("noise")

from api.arc_noise import (
    HandshakeState,
    fingerprint_hex,
    generate_site_key,
    public_key_bytes,
)
from api.arc_peer import MEDIA_AD


def test_ik_handshake_and_media_aead_round_trip():
    key_a = generate_site_key()
    key_b = generate_site_key()
    pub_b = public_key_bytes(key_b)

    init = HandshakeState.for_initiator(
        key_a, prologue=b"arc/v1", remote_static=pub_b, pattern="ik"
    )
    resp = HandshakeState.for_responder(key_b, prologue=b"arc/v1", pattern="ik")

    assert resp.read_message(init.write_message(b"arc.session")) == b"arc.session"
    assert init.read_message(resp.write_message(b"arc.ok")) == b"arc.ok"
    assert init.is_complete() and resp.is_complete()
    assert init.pattern == "ik" and resp.pattern == "ik"
    assert init.local_fingerprint() == fingerprint_hex(public_key_bytes(key_a))
    assert init.handshake_hash() == resp.handshake_hash()

    init_send, init_recv = init.split()
    resp_send, resp_recv = resp.split()
    blob = init_send.encrypt_with_ad(MEDIA_AD, b"ik-frame")
    assert resp_recv.decrypt_with_ad(MEDIA_AD, blob) == b"ik-frame"
    reply = resp_send.encrypt_with_ad(MEDIA_AD, b"back")
    assert init_recv.decrypt_with_ad(MEDIA_AD, reply) == b"back"


def test_ik_initiator_without_remote_falls_back_to_xx_factory():
    # Factory still builds XX when pattern=ik but remote missing.
    hs = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1", pattern="ik")
    assert hs.pattern == "xx"
