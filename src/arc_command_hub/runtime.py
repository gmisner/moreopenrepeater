"""Shared Hub process state for lab deployments (#604)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from contracts.arc_command_client import ChannelFreshnessPolicy

from .config import HubSettings
from .mock_sites import MockSiteDirectory
from .site_session_control import SiteSessionControlService, SiteSessionControlSettings


@dataclass
class HubProcessRuntime:
    """Process-wide mock site directory + monotonic clock for TX freshness."""

    settings: HubSettings
    sites: MockSiteDirectory
    _monotonic: Callable[[], float] = field(default_factory=time.monotonic)
    _control: SiteSessionControlService | None = field(default=None, init=False)

    @classmethod
    def from_settings(cls, settings: HubSettings) -> "HubProcessRuntime":
        policy = ChannelFreshnessPolicy()
        sites = MockSiteDirectory(settings.site_ids, policy=policy)
        mono = time.monotonic
        sites.touch_all(mono())
        runtime = cls(settings=settings, sites=sites, _monotonic=mono)
        control_settings = SiteSessionControlSettings(
            control_file=settings.site_session_control_file,
            control_socket=settings.site_session_control_socket,
        )
        if control_settings.control_file or control_settings.control_socket:
            runtime._control = SiteSessionControlService(
                sites=sites,
                settings=control_settings,
                _monotonic=mono,
            )
            runtime._control.start()
        return runtime

    def monotonic(self) -> float:
        return self._monotonic()

    def stop(self) -> None:
        if self._control is not None:
            self._control.stop()