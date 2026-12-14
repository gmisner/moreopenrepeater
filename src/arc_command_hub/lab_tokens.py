"""Mint RFC 9068 lab access tokens for Hub admission tests (#525)."""
from __future__ import annotations

from datetime import datetime, timedelta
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


def lab_jwks() -> dict[str, Any]:
    import base64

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
                "n": _b64_uint(_PUBLIC_NUMS.n),
                "e": _b64_uint(_PUBLIC_NUMS.e),
            }
        ]
    }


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
    return jwt.encode(payload, _PRIVATE_PEM, algorithm="RS256", headers=headers)


def mint_id_token_shaped(*, now: datetime) -> str:
    """ID-token shaped JWT — must fail Hub admission."""
    return mint_access_token(
        scopes=["monitor"],
        sites=None,
        now=now,
        typ="ID",
        extra_claims={"token_use": "id"},
    )