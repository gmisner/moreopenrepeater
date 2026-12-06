"""Arc deny-list checks (ADR 0011 §9 / #393).

v0 is a local operator list of site_ids and peer pubkey fingerprints (SHA-256
hex, full or short prefix). Checked on session setup and while the session is
up. Never owns GPIO/PTT — a hit only refuses / tears down the Arc session.
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

from controller.config.facets.arc import coerce_deny_pubkey_hashes, coerce_deny_site_ids

__all__ = [
    "coerce_deny_pubkey_hashes",
    "coerce_deny_site_ids",
    "fingerprint_denied",
    "is_denied",
    "normalize_fingerprint",
]


def normalize_fingerprint(value: str | None) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch in "0123456789abcdef")


def fingerprint_denied(fingerprint: str | None, deny_hashes: Iterable[str]) -> bool:
    needle = normalize_fingerprint(fingerprint)
    if not needle:
        return False
    for entry in deny_hashes:
        denied = normalize_fingerprint(str(entry or ""))
        if not denied:
            continue
        if needle == denied or needle.startswith(denied) or denied.startswith(needle):
            return True
    return False


def is_denied(
    *,
    site_id: int = 0,
    fingerprint: str | None = None,
    deny_site_ids: Sequence[int] = (),
    deny_pubkey_hashes: Sequence[str] = (),
) -> Optional[str]:
    """Return a short reason when denied, else None."""
    sid = int(site_id or 0) & 0xFFFFFFFF
    if sid > 0 and sid in {int(x) & 0xFFFFFFFF for x in deny_site_ids}:
        return "deny.site_id"
    if fingerprint_denied(fingerprint, deny_pubkey_hashes):
        return "deny.pubkey"
    return None
