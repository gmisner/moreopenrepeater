"""Environment-backed hub settings (management plane only)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class HubSettings:
    hub_id: str
    management_host: str
    management_port: int
    site_ids: tuple[str, ...]
    oidc_issuer: str | None
    local_auth_enabled: bool


def _split_sites(raw: str) -> tuple[str, ...]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(parts)


def settings_from_env(env: Mapping[str, str] | None = None) -> HubSettings:
    env = env or os.environ
    port_raw = (env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_PORT") or "9280").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 9280
    if not 1 <= port <= 65535:
        port = 9280
    sites_raw = env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_SITES") or "site_27175,site_1999"
    return HubSettings(
        hub_id=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_ID") or "hub_dispatch_1").strip(),
        management_host=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_HOST") or "0.0.0.0").strip(),
        management_port=port,
        site_ids=_split_sites(sites_raw),
        oidc_issuer=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_OIDC_ISSUER") or "").strip() or None,
        local_auth_enabled=(env.get("MOREOPENREPEATER_ARC_COMMAND_HUB_LOCAL_AUTH") or "1").strip() in ("1", "true", "yes"),
    )