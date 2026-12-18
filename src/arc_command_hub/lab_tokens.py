"""Mint RFC 9068 lab access tokens for Hub admission tests (#525).

In-process tests may use the import-time ephemeral key via ``lab_jwks()`` /
``mint_access_token()``. Separate-process lab WSS must persist public JWKS
(and keep the signing PEM with the issuer/harness) so Hub and client share
material — Hub never embeds the signing key.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from .auth import MOR_ARC_CLAIM, RFC9068_ACCESS_TYP

LAB_ISSUER = "https://auth.lab.mor/realms/arc"
LAB_AUDIENCE = "hub://hub_dispatch_1"
LAB_KID = "lab-m04-key-1"

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PRIVATE_PEM = _PRIVATE_KEY.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
)
_PUBLIC_NUMS = _PRIVATE_KEY.public_key().public_numbers()


def lab_jwks(*, private_pem: bytes | None = None) -> dict[str, Any]:
    import base64

    if private_pem is None:
        nums = _PUBLIC_NUMS
    else:
        key = serialization.load_pem_private_key(private_pem, password=None)
        nums = key.public_key().public_numbers()  # type: ignore[union-attr]

    def _b64_uint(val: int) -> str:
        length = (val.bit_length() + 7) // 8
        return base64.urlsafe_b64encode(val.to_bytes(length, "big")).decode().rstrip("=")

    return {
        "keys": [
            {
                "kty": "RSA",
                "kid": LAB_KID,
                "use": "sig",
                "alg": "RS256",
                "n": _b64_uint(nums.n),
                "e": _b64_uint(nums.e),
            }
        ]
    }


def write_lab_issuer_files(directory: str | Path) -> tuple[Path, Path]:
    """Persist public JWKS + owner-only signing PEM for a private harness directory.

    Creates ``directory`` with mode ``0700`` at mkdir time. Writes ``lab_issuer.pem``
    via a new private ``0600`` temp file then replaces, so regeneration of a
    previously world-readable PEM never leaves secret bytes under a loose mode.
    Hub processes should load only ``jwks.json`` (public); keep the PEM in the harness.
    """
    import os
    import stat
    import tempfile

    root = Path(directory)
    owner_only_dir = stat.S_IRWXU  # 0o700
    owner_only_file = stat.S_IRUSR | stat.S_IWUSR  # 0o600
    public_jwks = stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH  # 0o644

    if root.exists():
        if not root.is_dir():
            raise NotADirectoryError(f"lab issuer path is not a directory: {root}")
        os.chmod(root, owner_only_dir)
    else:
        root.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(root, owner_only_dir)
        # mkdir mode is masked by umask; force exact owner-only bits.
        os.chmod(root, owner_only_dir)

    jwks_path = root / "jwks.json"
    pem_path = root / "lab_issuer.pem"
    jwks_path.write_text(json.dumps(lab_jwks(), indent=2) + "\n", encoding="utf-8")
    os.chmod(jwks_path, public_jwks)

    fd, tmp_name = tempfile.mkstemp(prefix=".lab_issuer.", suffix=".pem.tmp", dir=root)
    try:
        os.fchmod(fd, owner_only_file)
        with os.fdopen(fd, "wb") as handle:
            handle.write(_PRIVATE_PEM)
        os.replace(tmp_name, pem_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    os.chmod(pem_path, owner_only_file)
    return jwks_path, pem_path


def load_lab_signing_pem(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def mint_access_token(
    *,
    subject: str = "operator_gear",
    scopes: list[str],
    sites: list[str] | None,
    now: datetime,
    ttl_s: float = 300,
    typ: str = RFC9068_ACCESS_TYP,
    audience: str = LAB_AUDIENCE,
    issuer: str = LAB_ISSUER,
    extra_claims: dict[str, Any] | None = None,
    private_pem: bytes | None = None,
) -> str:
    mor: dict[str, Any] = {"scopes": scopes}
    if sites is not None:
        mor["sites"] = sites
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "exp": int((now + timedelta(seconds=ttl_s)).timestamp()),
        "iat": int(now.timestamp()),
        "typ": typ,
        "jti": f"lab-{subject}-{int(now.timestamp())}",
        MOR_ARC_CLAIM: mor,
    }
    if extra_claims:
        payload.update(extra_claims)
    headers = {"kid": LAB_KID, "typ": "JWT"}
    return jwt.encode(payload, private_pem or _PRIVATE_PEM, algorithm="RS256", headers=headers)


def mint_id_token_shaped(*, now: datetime) -> str:
    """ID-token shaped JWT — must fail Hub admission."""
    return mint_access_token(
        scopes=["monitor"],
        sites=None,
        now=now,
        typ="ID",
        extra_claims={"token_use": "id"},
    )
