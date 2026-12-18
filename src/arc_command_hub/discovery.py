"""HTTPS discovery document for ARC Command Hub (#603)."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from contracts.arc_command_client import (
    HUB_DISCOVERY_WELL_KNOWN_PATH,
    ClientAuthMethod,
    HubAuthPolicy,
    HubDiscoveryDocument,
)

from .config import HubSettings
from .signaling_wss import is_loopback_host

__all__ = [
    "HUB_DISCOVERY_WELL_KNOWN_PATH",
    "build_discovery_document",
    "discovery_http_permitted",
    "hub_auth_policy_from_settings",
    "resolve_signaling_url",
    "validate_oidc_issuer",
    "validate_signaling_url",
]


def hub_auth_policy_from_settings(settings: HubSettings) -> HubAuthPolicy:
    return HubAuthPolicy(
        allowed_methods=[ClientAuthMethod.OIDC_AUTH_CODE_PKCE],
        oidc_issuer=settings.oidc_issuer,
        local_auth_enabled=settings.local_auth_enabled,
        dashboard_token_permitted=False,
    )


def _ip_is_publishable(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not addr.is_unspecified


def _hostname_is_publishable(host: str) -> bool:
    if not host or "*" in host:
        return False
    try:
        return _ip_is_publishable(ipaddress.ip_address(host))
    except ValueError:
        pass
    if len(host) > 253:
        return False
    labels = host.rstrip(".").split(".")
    if not labels or any(not label for label in labels):
        return False
    for label in labels:
        if len(label) > 63 or label.startswith("-") or label.endswith("-"):
            return False
        if not all(ch.isalnum() or ch == "-" for ch in label):
            return False
    return True


def _port_is_publishable(scheme: str, port: int | None) -> bool:
    if port is None:
        return scheme in ("https", "wss", "ws")
    if not 1 <= port <= 65535:
        return False
    return True


def _format_host_for_url(host: str) -> str | None:
    bare = host.strip()
    if bare.startswith("[") and bare.endswith("]"):
        bare = bare[1:-1]
    if not _hostname_is_publishable(bare):
        return None
    try:
        addr = ipaddress.ip_address(bare)
        if isinstance(addr, ipaddress.IPv6Address):
            return f"[{bare}]"
    except ValueError:
        pass
    return bare


def _validate_published_url(raw: str, *, allowed_schemes: frozenset[str]) -> str | None:
    candidate = raw.strip()
    if not candidate:
        return None
    try:
        parsed = urlparse(candidate)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in allowed_schemes:
        return None
    if parsed.username or parsed.password:
        return None
    if parsed.query or parsed.fragment:
        return None
    host = parsed.hostname
    if host is None or not _hostname_is_publishable(host):
        return None
    if not _port_is_publishable(parsed.scheme, port):
        return None
    return candidate


def validate_oidc_issuer(issuer: str) -> str | None:
    return _validate_published_url(issuer, allowed_schemes=frozenset({"https"}))


def validate_signaling_url(url: str, *, settings: HubSettings) -> str | None:
    allowed_schemes: frozenset[str]
    if settings.signaling_transport == "ws" and settings.signaling_clear_ws_opt_in:
        allowed_schemes = frozenset({"ws"})
    else:
        allowed_schemes = frozenset({"wss"})
    validated = _validate_published_url(url, allowed_schemes=allowed_schemes)
    if validated is None:
        return None
    parsed = urlparse(validated)
    if parsed.scheme == "ws" and not is_loopback_host(parsed.hostname or ""):
        return None
    return validated


def resolve_signaling_url(settings: HubSettings, *, bound_port: int) -> str | None:
    if not 1 <= bound_port <= 65535:
        return None
    explicit = (settings.signaling_public_url or "").strip()
    if explicit:
        return validate_signaling_url(explicit, settings=settings)
    public_host = (settings.signaling_public_host or "").strip()
    host_part = _format_host_for_url(public_host) if public_host else None
    if not host_part:
        return None
    if settings.signaling_transport == "ws":
        if not settings.signaling_clear_ws_opt_in or not is_loopback_host(public_host.strip("[]")):
            return None
    elif settings.signaling_transport != "wss":
        return None
    path = settings.signaling_path
    if not path.startswith("/"):
        path = "/" + path
    built = f"{settings.signaling_transport}://{host_part}:{bound_port}{path}"
    return validate_signaling_url(built, settings=settings)


def discovery_http_permitted(
    *,
    settings: HubSettings,
    bind_host: str,
    using_tls: bool,
) -> bool:
    """Networked discovery expects HTTPS; loopback clear HTTP requires explicit opt-in."""
    if using_tls:
        return True
    if not settings.management_clear_http_opt_in:
        return False
    return is_loopback_host(bind_host)


def build_discovery_document(
    settings: HubSettings,
    *,
    bound_signaling_port: int | None,
) -> HubDiscoveryDocument | None:
    if not settings.signaling_enabled or bound_signaling_port is None:
        return None
    issuer = validate_oidc_issuer((settings.oidc_issuer or "").strip())
    audience = (settings.signaling_audience or "").strip()
    if not issuer or not audience:
        return None
    signaling_url = resolve_signaling_url(settings, bound_port=bound_signaling_port)
    if not signaling_url:
        return None
    return HubDiscoveryDocument(
        hub_id=settings.hub_id,
        signaling_url=signaling_url,
        oidc_issuer=issuer,
        resource_audience=audience,
        auth_policy=hub_auth_policy_from_settings(settings),
    )