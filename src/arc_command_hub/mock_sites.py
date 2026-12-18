"""Mock MOR site session freshness for lab Hub (#543).

Real Hub↔site paths use authenticated TLS (optional mTLS) to each site's API;
this module never opens those sockets — it only models site-session age on the
Hub monotonic clock per ADR 0018.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from contracts.arc_command_client import (
    ChannelFreshnessPolicy,
    ChannelState,
    channel_state_from_site_session_age,
    site_session_age_s,
)


def site_id_from_channel(channel_id: str) -> str:
    if "." in channel_id:
        return channel_id.split(".", 1)[0]
    return channel_id


class MockSiteDirectory:
    """In-memory site-session timestamps for multi-site simulation."""

    def __init__(
        self,
        site_ids: tuple[str, ...],
        *,
        policy: ChannelFreshnessPolicy | None = None,
    ) -> None:
        self._policy = policy or ChannelFreshnessPolicy()
        self._last_update_monotonic_s: dict[str, float] = dict.fromkeys(site_ids, 0.0)
        self._disconnected: set[str] = set()

    @property
    def site_ids(self) -> tuple[str, ...]:
        return tuple(self._last_update_monotonic_s.keys())

    def touch_site(self, site_id: str, monotonic_s: float) -> None:
        if site_id not in self._last_update_monotonic_s:
            return
        self._disconnected.discard(site_id)
        self._last_update_monotonic_s[site_id] = monotonic_s

    def touch_all(self, monotonic_s: float) -> None:
        for site_id in self._last_update_monotonic_s:
            self.touch_site(site_id, monotonic_s)

    def mark_disconnected(self, site_id: str) -> None:
        if site_id in self._last_update_monotonic_s:
            self._disconnected.add(site_id)

    def site_state(self, site_id: str, hub_monotonic_now_s: float) -> ChannelState:
        """Mock site-session state keyed by exact configured site ID."""
        if site_id not in self._last_update_monotonic_s:
            return ChannelState.UNKNOWN
        age_s = site_session_age_s(self._last_update_monotonic_s[site_id], hub_monotonic_now_s)
        return channel_state_from_site_session_age(
            age_s,
            policy=self._policy,
            disconnected=site_id in self._disconnected,
        )

    def channel_state(self, channel_id: str, hub_monotonic_now_s: float) -> ChannelState:
        site_id = site_id_from_channel(channel_id)
        return self.site_state(site_id, hub_monotonic_now_s)

    def site_last_seen_at(
        self,
        site_id: str,
        hub_monotonic_now_s: float,
        wall_now: datetime,
    ) -> datetime:
        """Wall time of the last mock site-session observation (does not advance on poll)."""
        if site_id not in self._last_update_monotonic_s:
            return wall_now
        age_s = site_session_age_s(self._last_update_monotonic_s[site_id], hub_monotonic_now_s)
        observed = wall_now.astimezone(timezone.utc) - timedelta(seconds=age_s)
        return observed