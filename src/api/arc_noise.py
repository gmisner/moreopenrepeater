"""Arc Noise_XX facade over the vetted `noiseprotocol` package (#393).

Replaces production use of `spikes/arc_noise_xx.py` (lab-only; not wire-compatible
with this facade). Pattern: Noise_XX_25519_ChaChaPoly_SHA256. Cipher objects
expose `encrypt_with_ad` / `decrypt_with_ad` for Arc media (ADR 0010).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from noise.connection import Keypair, NoiseConnection

PROTOCOL_NAME = b"Noise_XX_25519_ChaChaPoly_SHA256"


def generate_site_key() -> bytes:
    """Fresh X25519 static private key (32 raw bytes)."""
    return X25519PrivateKey.generate().private_bytes_raw()


@dataclass
class CipherState:
    """Thin wrapper so Arc peer code keeps encrypt_with_ad / decrypt_with_ad."""

    _inner: object

    def encrypt_with_ad(self, ad: bytes, plaintext: bytes) -> bytes:
        return self._inner.encrypt_with_ad(ad, plaintext)

    def decrypt_with_ad(self, ad: bytes, ciphertext: bytes) -> bytes:
        return self._inner.decrypt_with_ad(ad, ciphertext)


class HandshakeState:
    """XX handshake with the same write/read/split shape as the old spike helper."""

    def __init__(self, conn: NoiseConnection, *, initiator: bool) -> None:
        self._conn = conn
        self.initiator = initiator
        self._complete = False

    @classmethod
    def for_initiator(cls, static: Optional[bytes] = None, prologue: bytes = b"") -> "HandshakeState":
        conn = NoiseConnection.from_name(PROTOCOL_NAME)
        conn.set_as_initiator()
        conn.set_prologue(prologue)
        conn.set_keypair_from_private_bytes(Keypair.STATIC, static or generate_site_key())
        conn.start_handshake()
        return cls(conn, initiator=True)

    @classmethod
    def for_responder(cls, static: Optional[bytes] = None, prologue: bytes = b"") -> "HandshakeState":
        conn = NoiseConnection.from_name(PROTOCOL_NAME)
        conn.set_as_responder()
        conn.set_prologue(prologue)
        conn.set_keypair_from_private_bytes(Keypair.STATIC, static or generate_site_key())
        conn.start_handshake()
        return cls(conn, initiator=False)

    def write_message(self, payload: bytes = b"") -> bytes:
        out = bytes(self._conn.write_message(payload))
        if self._conn.handshake_finished:
            self._complete = True
        return out

    def read_message(self, message: bytes) -> bytes:
        out = bytes(self._conn.read_message(message))
        if self._conn.handshake_finished:
            self._complete = True
        return out

    def is_complete(self) -> bool:
        return self._complete or bool(self._conn.handshake_finished)

    def split(self) -> tuple[CipherState, CipherState]:
        if not self.is_complete():
            raise RuntimeError("handshake incomplete")
        proto = self._conn.noise_protocol
        send = CipherState(proto.cipher_state_encrypt)
        recv = CipherState(proto.cipher_state_decrypt)
        return send, recv
