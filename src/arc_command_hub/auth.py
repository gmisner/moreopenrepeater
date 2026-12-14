"""Lab JWT admission for ARC Command Hub (#525 / ADR 0019)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import jwt
from jwt import PyJWKClient

from contracts import StructuredError
from contracts.arc_command_client import LeaseScope

RFC9068_ACCESS_TYP = "at+jwt"
MOR_ARC_CLAIM = "mor_arc"

# Reject obvious non-access material before signature verify (cheap guards).
_REFRESH_LIKE_SUBSTR = re.compile(r"refresh|id_token|dashboard", re.I)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified handset operator for one WSS connection."""

    issuer: str
    subject: str
    scopes: frozenset[LeaseScope]
    allowed_sites: frozenset[str] | None
    expires_at: datetime
    jti: str | None = None

    @property
    def principal_id(self) -> tuple[str, str]:
        return (self.issuer, self.subject)


@dataclass
class HubAuthState:
    """Shared revocation state across lab WSS sessions on one Hub process."""

    revoked_principals: set[tuple[str, str]] = field(default_factory=set)
    revoked_jtis: set[str] = field(default_factory=set)

    def revoke_principal(self, issuer: str, subject: str) -> None:
        self.revoked_principals.add((issuer, subject))

    def revoke_jti(self, jti: str) -> None:
        self.revoked_jtis.add(jti)

    def is_revoked(self, principal: AuthenticatedPrincipal) -> bool:
        if principal.principal_id in self.revoked_principals:
            return True
        if principal.jti and principal.jti in self.revoked_jtis:
            return True
        return False


def parse_authorization_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _lease_scopes_from_mor_arc(mor: Any) -> frozenset[LeaseScope]:
    if not isinstance(mor, dict):
        return frozenset()
    raw = mor.get("scopes")
    if not isinstance(raw, list):
        return frozenset()
    out: set[LeaseScope] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        try:
            out.add(LeaseScope(item))
        except ValueError:
            continue
    return frozenset(out)


def _sites_from_mor_arc(mor: Any) -> frozenset[str] | None:
    if not isinstance(mor, dict):
        return None
    raw = mor.get("sites")
    if raw is None:
        return None
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(str(s) for s in raw if isinstance(s, str) and s)


def principal_allows_ptt_on_channel(principal: AuthenticatedPrincipal, channel_id: str) -> bool:
    if LeaseScope.PTT_REQUEST not in principal.scopes:
        return False
    site = channel_id.split(".", 1)[0]
    if principal.allowed_sites is None:
        return False
    return site in principal.allowed_sites


class LabJWTVerifier:
    """RFC 9068 access-token verifier for one lab Hub audience + issuer."""

    def __init__(
        self,
        *,
        hub_audience: str,
        issuer: str,
        jwks_url: str | None = None,
        jwks_json: dict[str, Any] | None = None,
        algorithms: tuple[str, ...] = ("RS256",),
    ) -> None:
        self.hub_audience = hub_audience
        self.issuer = issuer
        self.algorithms = algorithms
        self._static_jwk: dict[str, Any] | None = None
        if jwks_json is not None:
            keys = jwks_json.get("keys") or []
            if not keys:
                raise ValueError("jwks_json must contain keys")
            self._static_jwk = keys[0]
        self._jwks_client = PyJWKClient(jwks_url) if jwks_url else None

    def verify_access_token(self, token: str, now: datetime) -> AuthenticatedPrincipal:
        if _REFRESH_LIKE_SUBSTR.search(token[:64]):
            raise jwt.InvalidTokenError("token class rejected before verify")
        if token.count(".") != 2:
            raise jwt.InvalidTokenError("not a JWT")

        key: Any
        if self._static_jwk is not None:
            key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(self._static_jwk))
        elif self._jwks_client is not None:
            key = self._jwks_client.get_signing_key_from_jwt(token).key
        else:
            raise ValueError("LabJWTVerifier needs jwks_json or jwks_url")

        claims = jwt.decode(
            token,
            key=key,
            algorithms=list(self.algorithms),
            audience=self.hub_audience,
            issuer=self.issuer,
            options={"verify_exp": False, "require": ["exp", "sub", "iss"]},
        )

        typ = claims.get("typ") or claims.get("token_use")
        if typ not in (RFC9068_ACCESS_TYP, "access"):
            raise jwt.InvalidTokenError("access token type required")

        mor = claims.get(MOR_ARC_CLAIM)
        scopes = _lease_scopes_from_mor_arc(mor)
        if not scopes:
            raise jwt.InvalidTokenError("mor_arc.scopes required for admission")

        exp = claims.get("exp")
        if not isinstance(exp, (int, float)):
            raise jwt.InvalidTokenError("exp required")
        expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)
        if expires_at <= now:
            raise jwt.ExpiredSignatureError("access token expired")

        allowed_sites = _sites_from_mor_arc(mor)
        jti = claims.get("jti")
        return AuthenticatedPrincipal(
            issuer=str(claims["iss"]),
            subject=str(claims["sub"]),
            scopes=scopes,
            allowed_sites=allowed_sites,
            expires_at=expires_at,
            jti=str(jti) if jti is not None else None,
        )


def admission_error(code: str, message: str, *, retryable: bool = False) -> StructuredError:
    return StructuredError(code=code, message=message, retryable=retryable)


def admit_bearer(
    token: str | None,
    *,
    verifier: LabJWTVerifier,
    auth_state: HubAuthState,
    now: datetime,
) -> tuple[AuthenticatedPrincipal | None, StructuredError | None]:
    if not token:
        return None, admission_error("auth.missing_bearer", "Authorization Bearer token required.", retryable=False)
    try:
        principal = verifier.verify_access_token(token, now)
    except jwt.ExpiredSignatureError:
        return None, admission_error("auth.token_expired", "Access token expired.", retryable=True)
    except jwt.InvalidTokenError:
        return None, admission_error("auth.token_rejected", "Access token rejected.", retryable=False)
    except Exception:
        return None, admission_error("auth.token_rejected", "Access token rejected.", retryable=False)

    if auth_state.is_revoked(principal):
        return None, admission_error("auth.revoked", "Operator credentials revoked.", retryable=False)
    return principal, None


def redact_bearer_for_log(authorization: str | None) -> str:
    """Safe logging helper — never emit raw tokens."""
    if not authorization:
        return "[no Authorization]"
    if authorization.lower().startswith("bearer "):
        return "Bearer [redacted]"
    return "[redacted]"