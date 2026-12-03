"""Secure Arc LAN spike — optional cryptography (present in API image deps)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

cryptography = pytest.importorskip("cryptography")


def _load_spike():
    path = Path(__file__).resolve().parents[2] / "spikes" / "arc_secure_lan_spike.py"
    spec = importlib.util.spec_from_file_location("arc_secure_lan_spike", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_noise_xx_handshake_and_encrypted_media_round_trip():
    mod = _load_spike()
    assert mod.run().startswith("arc secure lan ok")


def test_noise_xx_rejects_tampered_keyed_handshake_message():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    path = Path(__file__).resolve().parents[2] / "spikes" / "arc_noise_xx.py"
    spec = importlib.util.spec_from_file_location("arc_noise_xx", path)
    assert spec and spec.loader
    noise = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(noise)

    initiator = noise.HandshakeState.for_initiator(X25519PrivateKey.generate(), b"arc/v1")
    responder = noise.HandshakeState.for_responder(X25519PrivateKey.generate(), b"arc/v1")
    # Message 1 is cleartext (no AEAD yet). Tamper message 2 after ee keys the cipher.
    responder.read_message(initiator.write_message(b"x"))
    msg2 = bytearray(responder.write_message(b"y"))
    msg2[-1] ^= 0x01
    with pytest.raises(Exception):
        initiator.read_message(bytes(msg2))
