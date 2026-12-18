"""Mock MOR site session freshness for lab Hub (#543).

Real Hub↔site paths use authenticated TLS (optional mTLS) to each site's API;
this module never opens those sockets — it only models site-session age on the
Hub monotonic clock per ADR 0018.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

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


@dataclass(frozen=True, slots=True)
class SiteChannelSnapshot:
    """Atomic channel eligibility + site session generation for TX fencing."""

    channel_id: str
    site_id: str
    channel_state: ChannelState
    session_generation: int


class MockSiteDirectory:
    """In-memory site-session timestamps for multi-site simulation."""

    def __init__(
        self,
        site_ids: tuple[str, ...],
        *,
        policy: ChannelFreshnessPolicy | None = None,
    ) -> None:
        self._policy = policy or ChannelFreshnessPolicy()
        self._lock = threading.Lock()
        self._last_update_monotonic_s: dict[str, float] = dict.fromkeys(site_ids, 0.0)
        self._disconnected: set[str] = set()
        self._session_generation: dict[str, int] = dict.fromkeys(site_ids, 0)

    @property
    def site_ids(self) -> tuple[str, ...]:
        return tuple(self._last_update_monotonic_s.keys())

    def site_session_generation(self, site_id: str) -> int:
        with self._lock:
            return self._session_generation.get(site_id, 0)

    def site_channel_snapshot(self, channel_id: str, hub_monotonic_now_s: float) -> SiteChannelSnapshot:
        """Capture destination eligibility and session generation under one lock."""
        with self._lock:
            site_id = site_id_from_channel(channel_id)
            state = self._channel_state_unlocked(channel_id, hub_monotonic_now_s)
            generation = self._session_generation.get(site_id, 0)
            return SiteChannelSnapshot(
                channel_id=channel_id,
                site_id=site_id,
                channel_state=state,
                session_generation=generation,
            )

    def touch_site(self, site_id: str, monotonic_s: float) -> None:
        with self._lock:
            if site_id not in self._last_update_monotonic_s:
                return
            self._disconnected.discard(site_id)
            self._last_update_monotonic_s[site_id] = monotonic_s

    def touch_all(self, monotonic_s: float) -> None:
        with self._lock:
            for site_id in self._last_update_monotonic_s:
                self._disconnected.discard(site_id)
                self._last_update_monotonic_s[site_id] = monotonic_s

    def mark_disconnected(self, site_id: str) -> None:
        with self._lock:
            if site_id not in self._last_update_monotonic_s:
                return
            if site_id not in self._disconnected:
                self._session_generation[site_id] += 1
            self._disconnected.add(site_id)

    def channel_state(self, channel_id: str, hub_monotonic_now_s: float) -> ChannelState:
        with self._lock:
            return self._channel_state_unlocked(channel_id, hub_monotonic_now_s)

    def _channel_state_unlocked(self, channel_id: str, hub_monotonic_now_s: float) -> ChannelState:
        site_id = site_id_from_channel(channel_id)
        if site_id not in self._last_update_monotonic_s:
            return ChannelState.UNKNOWN
        age_s = site_session_age_s(self._last_update_monotonic_s[site_id], hub_monotonic_now_s)
        return channel_state_from_site_session_age(
            age_s,
            policy=self._policy,
            disconnected=site_id in self._disconnected,
        )