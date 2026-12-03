"""Minimal Noise_XX_25519_ChaChaPoly_SHA256 for the Arc LAN spike.

Spike-only. Not production Arc crypto. Uses the `cryptography` package already
present in the API image set. A future OpenArc reference library should prefer
a vetted Noise implementation and interop test vectors; this file exists to
prove the Arc session → encrypted media path on localhost.

Protocol name (Noise spec): Noise_XX_25519_ChaChaPoly_SHA256
Pattern XX: -> e; <- e, ee, s, es; -> s, se
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

PROTOCOL_NAME = b"Noise_XX_25519_ChaChaPoly_SHA256\x00\x00\x00\x00"
DH_LEN = 32
HASH_LEN = 32
KEY_LEN = 32


def _sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _hmac_sha256(key: bytes, data: bytes) -> bytes:
    import hmac

    return hmac.new(key, data, hashlib.sha256).digest()


def _hkdf(chaining_key: bytes, input_key_material: bytes, num_outputs: int = 2) -> tuple[bytes, ...]:
    temp_key = _hmac_sha256(chaining_key, input_key_material)
    output: list[bytes] = []
    last = b""
    for i in range(num_outputs):
        last = _hmac_sha256(temp_key, last + bytes([i + 1]))
        output.append(last)
    return tuple(output)


def _public_bytes(key: X25519PrivateKey | X25519PublicKey) -> bytes:
    if isinstance(key, X25519PrivateKey):
        return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def _dh(private: X25519PrivateKey, public: X25519PublicKey) -> bytes:
    return private.exchange(public)


@dataclass
class CipherState:
    key: bytes | None = None
    nonce: int = 0

    def initialize_key(self, key: bytes) -> None:
        self.key = key
        self.nonce = 0

    def _nonce_bytes(self) -> bytes:
        return b"\x00\x00\x00\x00" + struct.pack("<Q", self.nonce)

    def encrypt_with_ad(self, ad: bytes, plaintext: bytes) -> bytes:
        if self.key is None:
            return plaintext
        out = ChaCha20Poly1305(self.key).encrypt(self._nonce_bytes(), plaintext, ad)
        self.nonce += 1
        return out

    def decrypt_with_ad(self, ad: bytes, ciphertext: bytes) -> bytes:
        if self.key is None:
            return ciphertext
        out = ChaCha20Poly1305(self.key).decrypt(self._nonce_bytes(), ciphertext, ad)
        self.nonce += 1
        return out


@dataclass
class SymmetricState:
    ck: bytes
    h: bytes
    cipher: CipherState

    @classmethod
    def initialize(cls, protocol_name: bytes = PROTOCOL_NAME) -> "SymmetricState":
        if len(protocol_name) <= HASH_LEN:
            h = protocol_name.ljust(HASH_LEN, b"\x00")
        else:
            h = _sha256(protocol_name)
        return cls(ck=h, h=h, cipher=CipherState())

    def mix_key(self, input_key_material: bytes) -> None:
        self.ck, temp_k = _hkdf(self.ck, input_key_material, 2)
        self.cipher.initialize_key(temp_k)

    def mix_hash(self, data: bytes) -> None:
        self.h = _sha256(self.h + data)

    def mix_key_and_hash(self, input_key_material: bytes) -> None:
        self.ck, temp_h, temp_k = _hkdf(self.ck, input_key_material, 3)
        self.mix_hash(temp_h)
        self.cipher.initialize_key(temp_k)

    def encrypt_and_hash(self, plaintext: bytes) -> bytes:
        ciphertext = self.cipher.encrypt_with_ad(self.h, plaintext)
        self.mix_hash(ciphertext)
        return ciphertext

    def decrypt_and_hash(self, ciphertext: bytes) -> bytes:
        plaintext = self.cipher.decrypt_with_ad(self.h, ciphertext)
        self.mix_hash(ciphertext)
        return plaintext

    def split(self) -> tuple[CipherState, CipherState]:
        k1, k2 = _hkdf(self.ck, b"", 2)
        c1, c2 = CipherState(), CipherState()
        c1.initialize_key(k1)
        c2.initialize_key(k2)
        return c1, c2


@dataclass
class HandshakeState:
    symmetric: SymmetricState
    initiator: bool
    s: X25519PrivateKey
    e: X25519PrivateKey | None = None
    rs: X25519PublicKey | None = None
    re: X25519PublicKey | None = None
    message_patterns: list[list[str]] | None = None

    @classmethod
    def for_initiator(cls, static: X25519PrivateKey, prologue: bytes = b"") -> "HandshakeState":
        sym = SymmetricState.initialize()
        sym.mix_hash(prologue)
        return cls(
            symmetric=sym,
            initiator=True,
            s=static,
            message_patterns=[["e"], ["e", "ee", "s", "es"], ["s", "se"]],
        )

    @classmethod
    def for_responder(cls, static: X25519PrivateKey, prologue: bytes = b"") -> "HandshakeState":
        sym = SymmetricState.initialize()
        sym.mix_hash(prologue)
        return cls(
            symmetric=sym,
            initiator=False,
            s=static,
            message_patterns=[["e"], ["e", "ee", "s", "es"], ["s", "se"]],
        )

    def write_message(self, payload: bytes = b"") -> bytes:
        assert self.message_patterns
        pattern = self.message_patterns.pop(0)
        out = bytearray()
        for token in pattern:
            if token == "e":
                self.e = X25519PrivateKey.generate()
                pub = _public_bytes(self.e)
                out.extend(pub)
                self.symmetric.mix_hash(pub)
            elif token == "s":
                out.extend(self.symmetric.encrypt_and_hash(_public_bytes(self.s)))
            elif token == "ee":
                assert self.e and self.re
                self.symmetric.mix_key(_dh(self.e, self.re))
            elif token == "es":
                if self.initiator:
                    assert self.e and self.rs
                    self.symmetric.mix_key(_dh(self.e, self.rs))
                else:
                    assert self.s and self.re
                    self.symmetric.mix_key(_dh(self.s, self.re))
            elif token == "se":
                if self.initiator:
                    assert self.s and self.re
                    self.symmetric.mix_key(_dh(self.s, self.re))
                else:
                    assert self.e and self.rs
                    self.symmetric.mix_key(_dh(self.e, self.rs))
            else:
                raise ValueError(f"unknown token {token}")
        out.extend(self.symmetric.encrypt_and_hash(payload))
        return bytes(out)

    def read_message(self, message: bytes) -> bytes:
        assert self.message_patterns
        pattern = self.message_patterns.pop(0)
        offset = 0
        for token in pattern:
            if token == "e":
                self.re = X25519PublicKey.from_public_bytes(message[offset : offset + DH_LEN])
                offset += DH_LEN
                self.symmetric.mix_hash(_public_bytes(self.re))
            elif token == "s":
                # encrypted static: DH_LEN + 16 tag when keyed, else DH_LEN
                size = DH_LEN + (16 if self.symmetric.cipher.key is not None else 0)
                raw = self.symmetric.decrypt_and_hash(message[offset : offset + size])
                offset += size
                self.rs = X25519PublicKey.from_public_bytes(raw)
            elif token == "ee":
                assert self.e and self.re
                self.symmetric.mix_key(_dh(self.e, self.re))
            elif token == "es":
                if self.initiator:
                    assert self.e and self.rs
                    self.symmetric.mix_key(_dh(self.e, self.rs))
                else:
                    assert self.s and self.re
                    self.symmetric.mix_key(_dh(self.s, self.re))
            elif token == "se":
                if self.initiator:
                    assert self.s and self.re
                    self.symmetric.mix_key(_dh(self.s, self.re))
                else:
                    assert self.e and self.rs
                    self.symmetric.mix_key(_dh(self.e, self.rs))
            else:
                raise ValueError(f"unknown token {token}")
        return self.symmetric.decrypt_and_hash(message[offset:])

    def is_complete(self) -> bool:
        return not self.message_patterns

    def split(self) -> tuple[CipherState, CipherState]:
        if not self.is_complete():
            raise RuntimeError("handshake incomplete")
        c1, c2 = self.symmetric.split()
        # Initiator sends with c1, receives with c2; responder opposite.
        if self.initiator:
            return c1, c2
        return c2, c1


def generate_site_key() -> X25519PrivateKey:
    return X25519PrivateKey.generate()


def public_key_bytes(key: X25519PrivateKey) -> bytes:
    return _public_bytes(key)
