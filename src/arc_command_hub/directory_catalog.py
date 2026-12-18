"""Lab channel directory rows for ARC Command Hub (#531)."""
from __future__ import annotations

from datetime import datetime

from contracts.arc_command_client import ChannelRef, ChannelState

from .auth import AuthenticatedPrincipal
from .mock_sites import MockSiteDirectory, site_id_from_channel


def lab_channel_catalog(*, site_ids: tuple[str, ...], hub_id: str, now: datetime) -> list[ChannelRef]:
    rows: list[ChannelRef] = []
    if "site_27175" in site_ids:
        rows.extend(
            [
                ChannelRef(
                    channel_id="site_27175.main",
                    site_id="site_27175",
                    label="W7DAM 447.725 MHz FM",
                    talkgroup_id=1,
                    service_class="amateur",
                    ptt_allowed=True,
                    state=ChannelState.ONLINE,
                    last_seen_at=now,
                ),
                ChannelRef(
                    channel_id="site_27175.ip",
                    site_id="site_27175",
                    label="W7DAM IP bridge",
                    talkgroup_id=2,
                    service_class="amateur",
                    ptt_allowed=True,
                    state=ChannelState.ONLINE,
                    last_seen_at=now,
                ),
            ]
        )
    if "site_1999" in site_ids:
        rows.append(
            ChannelRef(
                channel_id="site_1999.main",
                site_id="site_1999",
                label="N7ABC GMRS TG 312",
                talkgroup_id=312,
                service_class="gmrs",
                ptt_allowed=True,
                state=ChannelState.ONLINE,
                last_seen_at=now,
            )
        )
    if len(site_ids) > 1:
        rows.append(
            ChannelRef(
                channel_id=f"{hub_id}.multisite_club",
                site_id=hub_id,
                label="Club net (multi-site)",
                talkgroup_id=9001,
                service_class="amateur",
                ptt_allowed=True,
                state=ChannelState.ONLINE,
                last_seen_at=now,
            )
        )
    return rows


def _visible_for_principal(principal: AuthenticatedPrincipal, ref: ChannelRef) -> bool:
    if principal.allowed_sites is None:
        return True
    return ref.site_id in principal.allowed_sites or not ref.site_id.startswith("site_")


def _ptt_allowed_for_principal(principal: AuthenticatedPrincipal, ref: ChannelRef) -> bool:
    if not ref.ptt_allowed:
        return False
    if principal.allowed_sites is None:
        return False
    if ref.site_id.startswith("site_"):
        return ref.site_id in principal.allowed_sites
    return bool(principal.allowed_sites)


def filter_directory_for_principal(
    channels: list[ChannelRef],
    principal: AuthenticatedPrincipal,
) -> list[ChannelRef]:
    scoped: list[ChannelRef] = []
    for ref in channels:
        if not _visible_for_principal(principal, ref):
            continue
        ptt = _ptt_allowed_for_principal(principal, ref)
        scoped.append(ref.model_copy(update={"ptt_allowed": ptt}))
    return scoped


def channel_row_state(channel_id: str, sites: MockSiteDirectory, hub_monotonic_s: float) -> ChannelState:
    return sites.channel_state(channel_id, hub_monotonic_s)


def site_id_from_channel_id(channel_id: str) -> str:
    return site_id_from_channel(channel_id)


def site_visible_for_principal(principal: AuthenticatedPrincipal, site_id: str) -> bool:
    if not site_id.startswith("site_"):
        return principal.allowed_sites is not None and bool(principal.allowed_sites)
    if principal.allowed_sites is None:
        return True
    return site_id in principal.allowed_sites


def aggregate_channel_states(states: list[ChannelState]) -> ChannelState:
    """Hub lab aggregate — offline wins, then unknown, stale, degraded, online."""
    if ChannelState.OFFLINE in states:
        return ChannelState.OFFLINE
    if ChannelState.UNKNOWN in states:
        return ChannelState.UNKNOWN
    if ChannelState.STALE in states:
        return ChannelState.STALE
    if ChannelState.DEGRADED in states:
        return ChannelState.DEGRADED
    if ChannelState.ONLINE in states:
        return ChannelState.ONLINE
    return ChannelState.UNKNOWN
