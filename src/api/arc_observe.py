"""Structured Arc observability helpers (ADR 0011 §24 / #393).

Emits versioned dotted events via ``observability.log_event`` with correlation
ids. Never logs audio, DTMF digits, or raw key material — fingerprints and
site/peer ids only.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from observability import log_event

_logger = logging.getLogger("moreopenrepeater.arc")

# Stable event names (ADR 0011 §24).
ARC_SESSION_UP = "arc.session.up"
ARC_SESSION_DOWN = "arc.session.down"
ARC_SESSION_REJECT = "arc.session.reject"
ARC_LINK_UP = "arc.link.up"
ARC_LINK_DOWN = "arc.link.down"
ARC_LINK_KEYED = "arc.link.keyed"
ARC_LINK_UNKEYED = "arc.link.unkeyed"
ARC_DEGRADED = "arc.degraded"
ARC_DENY = "arc.deny"


_SECRET_KEYS = frozenset({
    "static_key",
    "site_static_key",
    "peer_static_pubkey",
    "private_key",
    "password",
    "token",
    "cipher",
    "payload",
    "audio",
    "dtmf",
    "digit",
    "digits",
})


def _scrub(context: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in context.items():
        name = str(key)
        lowered = name.lower()
        if lowered in _SECRET_KEYS or "static_key" in lowered or "private" in lowered:
            continue
        if value is None or value == "":
            continue
        if isinstance(value, (str, int, float, bool)):
            out[name] = value
        else:
            out[name] = str(value)[:80]
    return out


def emit_arc(
    event: str,
    message: Optional[str] = None,
    *,
    severity: int = logging.INFO,
    correlation_id: Optional[str] = None,
    error_code: Optional[str] = None,
    **context: Any,
) -> None:
    """Emit one Arc structured event (no audio / DTMF / raw keys)."""
    log_event(
        _logger,
        severity,
        event,
        message,
        error_code=error_code,
        correlation_id=correlation_id,
        facts_in_text=False,
        **_scrub(context),
    )
