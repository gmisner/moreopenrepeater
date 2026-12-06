"""Arc Noise facade over the vetted `noiseprotocol` package (#393).

Default pattern: Noise_XX_25519_ChaChaPoly_SHA256.
Optional IK: Noise_IK_25519_ChaChaPoly_SHA256 when the peer static pubkey is known
(ADR 0010). Cipher objects expose `encrypt_with_ad` / `decrypt_with_ad` for Arc
media and signaling.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from noise.connection import Keypair, NoiseConnection

PROTOCOL_XX = b"Noise_XX_25519_ChaChaPoly_SHA256"
PROTOCOL_IK = b"Noise_IK_25519_ChaChaPoly_SHA256"
# Back-compat alias used by older imports/tests.
PROTOCOL_NAME = PROTOCOL_XX


def generate_site_key() -> bytes:
    """Fresh X25519 static private key (32 raw bytes)."""
    return X25519PrivateKey.generate().private_bytes_raw()


def public_key_bytes(static_private: bytes) -> bytes:
    """X25519 public key (32 raw bytes) for a static private key."""
    return X25519PrivateKey.from_private_bytes(static_private).public_key().public_bytes_raw()


def parse_key_hex(value: str | bytes | None, *, expect_len: int = 32) -> Optional[bytes]:
    """Parse a hex key string; return None when empty/invalid."""
    if value is None:
        return None
    if isinstance(value, bytes):
        raw = value
    else:
        text = str(value).strip().replace(":", "").replace(" ", "")
        if not text:
            return None
        try:
            raw = bytes.fromhex(text)
        except ValueError:
            return None
    if len(raw) != expect_len:
        return None
    return raw


def fingerprint_hex(public: bytes, *, chars: int = 16) -> str:
    """Short SHA-256 fingerprint of a public key (never log the raw key)."""
    digest = hashlib.sha256(public).hexdigest()
    return digest[: max(8, chars)]


def validate_public_key(public: bytes) -> bool:
    try:
        X25519PublicKey.from_public_bytes(public)
        return True
    except Exception:
        return False


@dataclass
class CipherState:
    """Thin wrapper so Arc peer code keeps encrypt_with_ad / decrypt_with_ad."""

    _inner: object

    def encrypt_with_ad(self, ad: bytes, plaintext: bytes) -> bytes:
        return self._inner.encrypt_with_ad(ad, plaintext)

    def decrypt_with_ad(self, ad: bytes, ciphertext: bytes) -> bytes:
        return self._inner.decrypt_with_ad(ad, ciphertext)


class HandshakeState:
    """XX or IK handshake with the same write/read/split shape as the spike helper."""

    def __init__(
        self,
        conn: NoiseConnection,
        *,
        initiator: bool,
        pattern: str,
        local_static: bytes,
        remote_static: Optional[bytes] = None,
    ) -> None:
        self._conn = conn
        self.initiator = initiator
        self.pattern = pattern  # "xx" | "ik"
        self.local_static = local_static
        self.remote_static = remote_static
        self._complete = False

    @classmethod
    def for_initiator(
        cls,
        static: Optional[bytes] = None,
        prologue: bytes = b"",
        *,
        remote_static: Optional[bytes] = None,
        pattern: str = "xx",
    ) -> "HandshakeState":
        local = static or generate_site_key()
        use_ik = pattern == "ik" and remote_static is not None
        name = PROTOCOL_IK if use_ik else PROTOCOL_XX
        conn = NoiseConnection.from_name(name)
        conn.set_as_initiator()
        conn.set_prologue(prologue)
        conn.set_keypair_from_private_bytes(Keypair.STATIC, local)
        if use_ik:
            conn.set_keypair_from_public_bytes(Keypair.REMOTE_STATIC, remote_static)
        conn.start_handshake()
        return cls(
            conn,
            initiator=True,
            pattern="ik" if use_ik else "xx",
            local_static=local,
            remote_static=remote_static if use_ik else None,
        )

    @classmethod
    def for_responder(
        cls,
        static: Optional[bytes] = None,
        prologue: bytes = b"",
        *,
        remote_static: Optional[bytes] = None,
        pattern: str = "xx",
    ) -> "HandshakeState":
        local = static or generate_site_key()
        use_ik = pattern == "ik"
        name = PROTOCOL_IK if use_ik else PROTOCOL_XX
        conn = NoiseConnection.from_name(name)
        conn.set_as_responder()
        conn.set_prologue(prologue)
        conn.set_keypair_from_private_bytes(Keypair.STATIC, local)
        # Responder IK learns initiator static during handshake; optional pin
        # is checked by the transport after completion via handshake_hash / pin.
        if use_ik and remote_static is not None:
            # Some stacks pre-set remote; noiseprotocol IK responder does not require it.
            pass
        conn.start_handshake()
        return cls(
            conn,
            initiator=False,
            pattern="ik" if use_ik else "xx",
            local_static=local,
            remote_static=remote_static,
        )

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

    def handshake_hash(self) -> bytes:
        return bytes(self._conn.get_handshake_hash())

    def local_public(self) -> bytes:
        return public_key_bytes(self.local_static)

    def local_fingerprint(self) -> str:
        return fingerprint_hex(self.local_public())

    def split(self) -> tuple[CipherState, CipherState]:
        if not self.is_complete():
            raise RuntimeError("handshake incomplete")
        proto = self._conn.noise_protocol
        send = CipherState(proto.cipher_state_encrypt)
        recv = CipherState(proto.cipher_state_decrypt)
        return send, recv
