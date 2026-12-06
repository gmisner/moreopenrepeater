"""Scrub secrets from config / snapshot exports (ADR 0011 §10).

Local StateStore persistence keeps real values. Dashboard GET, settings
download, backups, and support bundles must not carry site private keys.
"""
from __future__ import annotations

from typing import Any, Mapping

# Flat RepeaterConfig field names that must never leave the box in plain form.
SECRET_CONFIG_KEYS = frozenset({"arc_site_static_key"})


def redact_config_secrets(flat: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with secret fields blanked (empty string)."""
    out = dict(flat)
    for key in SECRET_CONFIG_KEYS:
        if out.get(key):
            out[key] = ""
    return out


def redact_snapshot_secrets(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Redact secrets inside an export_snapshot-shaped dict."""
    out = dict(snapshot)
    config = out.get("config")
    if isinstance(config, Mapping):
        out["config"] = redact_config_secrets(config)
    return out


def keep_write_only_secrets(overrides: dict[str, Any]) -> dict[str, Any]:
    """Blank write-only secret fields mean "keep saved"; drop them from the patch.

    Explicit ``None`` (from ``clear_<name>``) becomes empty string so the key
    is cleared on disk.
    """
    out = dict(overrides)
    for key in SECRET_CONFIG_KEYS:
        if key not in out:
            continue
        value = out[key]
        if value is None:
            out[key] = ""
        elif value == "":
            out.pop(key)
    return out


def redact_change_value(key: str, value: Any) -> Any:
    """Mask secret values in audit detail strings."""
    if key in SECRET_CONFIG_KEYS and value not in (None, "", False):
        return "[redacted]"
    return value


def mirror_arc_primary_peer(overrides: dict[str, Any]) -> dict[str, Any]:
    """When ``arc_peers`` is patched, mirror the primary row into legacy fields."""
    if "arc_peers" not in overrides:
        return overrides
    from controller.config.facets.arc import coerce_arc_peers

    out = dict(overrides)
    try:
        peers = coerce_arc_peers(out.get("arc_peers") or [])
    except TypeError:
        return out
    primary = None
    for peer in peers:
        if not peer.enabled:
            continue
        if (peer.host and peer.port > 0) or peer.site_id > 0:
            primary = peer
            break
    if primary is None:
        return out
    out["arc_peer_host"] = primary.host
    out["arc_peer_port"] = primary.port
    out["arc_peer_site_id"] = primary.site_id
    out["arc_peer_static_pubkey"] = primary.static_pubkey
    return out
