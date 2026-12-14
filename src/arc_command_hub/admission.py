"""WSS admission gate — Bearer before signaling (#525)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from contracts import StructuredError, utc_now

from .auth import (
    AuthenticatedPrincipal,
    HubAuthState,
    LabJWTVerifier,
    admit_bearer,
    parse_authorization_bearer,
)


@dataclass
class AdmissionRegistry:
    """Tracks admitted principals for lab two-session isolation tests."""

    sessions: dict[str, AuthenticatedPrincipal] = field(default_factory=dict)

    def register(self, session_id: str, principal: AuthenticatedPrincipal) -> None:
        self.sessions[session_id] = principal

    def drop(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)

    def other_sessions(self, session_id: str) -> list[AuthenticatedPrincipal]:
        return [p for sid, p in self.sessions.items() if sid != session_id]


@dataclass
class WSSAdmissionGate:
    verifier: LabJWTVerifier
    auth_state: HubAuthState
    registry: AdmissionRegistry = field(default_factory=AdmissionRegistry)
    _now: Callable[[], datetime] = field(default_factory=utc_now)

    def admit_connection(
        self,
        authorization_header: str | None,
        *,
        session_id: str,
        now: datetime | None = None,
    ) -> tuple[AuthenticatedPrincipal | None, StructuredError | None]:
        at = now or self._now()
        token = parse_authorization_bearer(authorization_header)
        principal, err = admit_bearer(
            token,
            verifier=self.verifier,
            auth_state=self.auth_state,
            now=at,
        )
        if err is not None or principal is None:
            return None, err
        self.registry.register(session_id, principal)
        return principal, None

    def disconnect(self, session_id: str) -> None:
        self.registry.drop(session_id)