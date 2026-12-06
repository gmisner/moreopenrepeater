"""Arc Noise facade over noiseprotocol (#393)."""
from __future__ import annotations

import pytest

pytest.importorskip("noise")

from api.arc_noise import HandshakeState, generate_site_key
from api.arc_peer import MEDIA_AD


def test_xx_handshake_and_media_aead_round_trip():
    init = HandshakeState.for_initiator(generate_site_key(), prologue=b"arc/v1")
    resp = HandshakeState.for_responder(generate_site_key(), prologue=b"arc/v1")

    assert resp.read_message(init.write_message(b"arc.session")) == b"arc.session"
    assert init.read_message(resp.write_message(b"arc.ok")) == b"arc.ok"
    assert resp.read_message(init.write_message(b"")) == b""
    assert init.is_complete() and resp.is_complete()

    init_send, init_recv = init.split()
    resp_send, resp_recv = resp.split()

    ciphertext = init_send.encrypt_with_ad(MEDIA_AD, b"lpcm-frame")
    assert resp_recv.decrypt_with_ad(MEDIA_AD, ciphertext) == b"lpcm-frame"

    reply = resp_send.encrypt_with_ad(MEDIA_AD, b"back")
    assert init_recv.decrypt_with_ad(MEDIA_AD, reply) == b"back"


def test_wrong_ad_rejects():
    init = HandshakeState.for_initiator(prologue=b"arc/v1")
    resp = HandshakeState.for_responder(prologue=b"arc/v1")
    resp.read_message(init.write_message(b""))
    init.read_message(resp.write_message(b""))
    resp.read_message(init.write_message(b""))
    send, _ = init.split()
    _, recv = resp.split()
    blob = send.encrypt_with_ad(MEDIA_AD, b"x")
    with pytest.raises(Exception):
        recv.decrypt_with_ad(b"not-media", blob)
