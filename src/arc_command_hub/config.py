"""Environment-backed hub settings (management + lab signaling)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, Mapping

Transport = Literal["wss", "ws"]


@dataclass(frozen=True)
class HubSettings:
    hub_id: str
    management_host: str
    management_port: int
    site_ids: tuple[str, ...]
    oidc_issuer: str | None
    local_auth_enabled: bool
    signaling_enabled: bool = False
    signaling_host: str = "127.0.0.1"
    signaling_port: int = 9281
    signaling_path: str = "/signaling"
    # Networked lab default is WSS; clear WS requires opt-in + loopback (Architect #591).
    signaling_transport: Transport = "wss"
    signaling_clear_ws_opt_in: bool = False
    signaling_tls_certfile: str | None = None
    signaling_tls_keyfile: str | None = None
    signaling_tls_ca_certs: str | None = None
    # Separate-process lab: file-backed public JWKS + issuer/audience (signing key stays with harness).
    signaling_audience: str | None = None
    signaling_jwks_path: str | None = None
    signaling_public_url: str | None = None
    signaling_public_host: str | None = None
    management_tls_certfile: str | None = None
    management_tls_keyfile: str | None = None
    management_clear_http_opt_in: bool = False
    watch_read_snapshot_path: str | None = None


def _split_sites(raw: str) -> tuple[str, ...]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(parts)


def _port(env: Mapping[str, str], key: str, default: int) -> int:
    raw = (env.get(key) or str(default)).strip()
    try:
        port = int(raw)
    except ValueError:
        return default
    if not 1 <= port <= 65535:
        return default
    return port


def _truthy(env: Mapping[str, str], key: str, default: str = "0") -> bool:
    return (env.get(key) or default).strip().lower() in ("1", "true", "yes")


def settings_from_env(env: Mapping[str, str] | None = None) -> HubSettings:
    env = env or os.environ
    sites_raw = env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SITES") or "site_27175,site_1999"
    path = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_PATH") or "/signaling").strip() or "/signaling"
    if not path.startswith("/"):
        path = "/" + path
    clear_ws = _truthy(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_CLEAR_WS", "0")
    transport_raw = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TRANSPORT") or "").strip().lower()
    if transport_raw in ("wss", "ws"):
        transport: Transport = transport_raw  # type: ignore[assignment]
    else:
        # Prefer clear WS only when explicitly opted in; otherwise WSS.
        transport = "ws" if clear_ws else "wss"
    cert = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_CERT") or "").strip() or None
    key = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_KEY") or "").strip() or None
    ca = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_TLS_CA") or "").strip() or None
    audience = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_AUDIENCE") or "").strip() or None
    jwks_path = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_JWKS_PATH") or "").strip() or None
    signaling_public_url = (
        env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_PUBLIC_URL") or ""
    ).strip() or None
    signaling_public_host = (
        env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_PUBLIC_HOST") or ""
    ).strip() or None
    mgmt_cert = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_MANAGEMENT_TLS_CERT") or "").strip() or None
    mgmt_key = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_MANAGEMENT_TLS_KEY") or "").strip() or None
    watch_read = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_WATCH_READ_SNAPSHOT_PATH") or "").strip() or None
    return HubSettings(
        hub_id=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_ID") or "hub_dispatch_1").strip(),
        management_host=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_HOST") or "0.0.0.0").strip(),
        management_port=_port(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_PORT", 9280),
        site_ids=_split_sites(sites_raw),
        oidc_issuer=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_OIDC_ISSUER") or "").strip() or None,
        local_auth_enabled=_truthy(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_LOCAL_AUTH", "1"),
        signaling_enabled=_truthy(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING", "0"),
        signaling_host=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_HOST") or "127.0.0.1").strip(),
        signaling_port=_port(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_SIGNALING_PORT", 9281),
        signaling_path=path,
        signaling_transport=transport,
        signaling_clear_ws_opt_in=clear_ws,
        signaling_tls_certfile=cert,
        signaling_tls_keyfile=key,
        signaling_tls_ca_certs=ca,
        signaling_audience=audience,
        signaling_jwks_path=jwks_path,
        signaling_public_url=signaling_public_url,
        signaling_public_host=signaling_public_host,
        management_tls_certfile=mgmt_cert,
        management_tls_keyfile=mgmt_key,
        management_clear_http_opt_in=_truthy(env, "MOREOPENREPEATER_ARC_COMMAND_HUB_MANAGEMENT_CLEAR_HTTP", "0"),
        watch_read_snapshot_path=watch_read,
    )
