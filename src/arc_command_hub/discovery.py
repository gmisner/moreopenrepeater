"""HTTPS discovery document for ARC Command Hub (#603)."""
from __future__ import annotations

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
]


def hub_auth_policy_from_settings(settings: HubSettings) -> HubAuthPolicy:
    return HubAuthPolicy(
        allowed_methods=[ClientAuthMethod.OIDC_AUTH_CODE_PKCE],
        oidc_issuer=settings.oidc_issuer,
        local_auth_enabled=settings.local_auth_enabled,
        dashboard_token_permitted=False,
    )


def resolve_signaling_url(settings: HubSettings, *, bound_port: int | None = None) -> str:
    explicit = (settings.signaling_public_url or "").strip()
    if explicit:
        return explicit
    port = bound_port if bound_port is not None else settings.signaling_port
    host = (settings.signaling_public_host or settings.signaling_host).strip()
    path = settings.signaling_path
    if not path.startswith("/"):
        path = "/" + path
    return f"{settings.signaling_transport}://{host}:{port}{path}"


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
    bound_signaling_port: int | None = None,
) -> HubDiscoveryDocument | None:
    issuer = (settings.oidc_issuer or "").strip()
    audience = (settings.signaling_audience or "").strip()
    if not issuer or not audience:
        return None
    watch_path = (settings.watch_read_snapshot_path or "").strip().lstrip("/") or None
    return HubDiscoveryDocument(
        hub_id=settings.hub_id,
        signaling_url=resolve_signaling_url(settings, bound_port=bound_signaling_port),
        oidc_issuer=issuer,
        resource_audience=audience,
        auth_policy=hub_auth_policy_from_settings(settings),
        watch_read_snapshot_path=watch_path,
    )
