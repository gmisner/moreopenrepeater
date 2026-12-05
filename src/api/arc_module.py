"""API-side Arc link module (ADR 0011, issue #393).

Disabled by default. Never owns GPIO/PTT. When enabled with a pinned peer and
a ready session, inbound ARC1 media KEYUP/END flags feed the core only via
`link_event` / `RemoteKeyed` (`LINK_ARC_NODE`). Audio mix into LinkAudio is a
later slice.

Spike loopback remains an admin self-check behind `arc_spike_loopback`.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from .arc_peer import ArcPeerSession
from .service import LINK_ARC_NODE

_logger = logging.getLogger("moreopenrepeater.arc")

ROOT = Path(__file__).resolve().parents[2]


class ArcModuleError(Exception):
    """Operator-facing Arc failure (config / spike / peer), not RF."""


class ArcModule:
    """Optional Arc interconnect module living beside AllStar/DMR in the API."""

    def __init__(
        self,
        config: Callable[[], Mapping[str, Any] | Any],
        service: Any = None,
    ) -> None:
        """`config` returns the current repeater config. `service` is the
        CoreHandle used for `handle_link_event` when a peer session runs."""
        self._config = config
        self._service = service
        self._started = False
        self._peer: Optional[ArcPeerSession] = None
        if service is not None:
            self._peer = ArcPeerSession(service)

    def attach_service(self, service: Any) -> None:
        """Wire the core handle after construction (runtime build)."""
        self._service = service
        prev = self._peer
        self._peer = ArcPeerSession(service)
        if prev is not None and prev.peer_configured():
            self._peer.configure_peer(prev.peer_host, prev.peer_port)

    def _cfg(self) -> Any:
        return self._config()

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._cfg()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_enabled", False))

    @property
    def site_id(self) -> int:
        try:
            return int(self._field("arc_site_id", 0) or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def spike_loopback(self) -> bool:
        return bool(self._field("arc_spike_loopback", False))

    @property
    def peer_host(self) -> str:
        return str(self._field("arc_peer_host", "") or "").strip()

    @property
    def peer_port(self) -> int:
        try:
            return int(self._field("arc_peer_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def listen_port(self) -> int:
        try:
            return int(self._field("arc_listen_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def gmrs_mode(self) -> bool:
        return bool(self._field("gmrs_mode", False))

    def blocked_reason(self) -> Optional[str]:
        if not self.enabled:
            return "disabled"
        if self.gmrs_mode:
            return "gmrs_wireline_forbidden"
        return None

    @property
    def active(self) -> bool:
        return self.blocked_reason() is None

    def status(self) -> dict[str, Any]:
        reason = self.blocked_reason()
        peer = self._peer.status() if self._peer else None
        link_state = "down"
        if peer and peer.get("linked"):
            link_state = "up"
        if peer and peer.get("keyed"):
            link_state = "keyed"
        peers = []
        if peer and (peer.get("peer_host") or peer.get("linked") or peer.get("session_ready")):
            peers = [peer]
        return {
            "enabled": self.enabled,
            "active": reason is None,
            "site_id": self.site_id,
            "spike_loopback": self.spike_loopback,
            "peer_host": self.peer_host,
            "peer_port": self.peer_port,
            "listen_port": self.listen_port,
            "link_state": link_state,
            "node_id": LINK_ARC_NODE,
            "started": self._started and reason is None,
            "blocked_reason": reason,
            "peers": peers,
        }

    def start(self) -> None:
        """Activate when enabled and not GMRS-blocked; configure pinned peer."""
        reason = self.blocked_reason()
        if reason == "disabled":
            self._started = False
            if self._peer:
                self._peer.reset()
            return
        if reason == "gmrs_wireline_forbidden":
            self._started = False
            if self._peer:
                self._peer.reset()
            _logger.info("arc.refused_gmrs site_id=%s", self.site_id)
            return
        self._started = True
        if self._peer:
            self._peer.configure_peer(self.peer_host, self.peer_port)

    def stop(self) -> None:
        self._started = False
        if self._peer:
            self._peer.reset()

    def mark_session_ready(self, ready: bool = True) -> None:
        """Call after Noise completes (or from tests). No-op when inactive."""
        if not self.active or self._peer is None:
            raise ArcModuleError("Arc is not active")
        if ready and not self._peer.peer_configured():
            raise ArcModuleError("pinned peer host/port not configured")
        self._peer.configure_peer(self.peer_host, self.peer_port)
        self._peer.mark_session_ready(ready)

    def ingest_media_datagram(self, data: bytes, source: tuple[str, int]) -> bool:
        """Feed one UDP payload into the peer session. Returns True if parsed."""
        if not self.active or self._peer is None:
            return False
        return self._peer.handle_datagram(data, source) is not None

    def tick(self) -> None:
        """Watchdog: unkey if media stops."""
        if self._peer:
            self._peer.tick_unkey_watchdog()

    def run_spike_loopback(self) -> str:
        """Run the LAN loopback spike once. Requires enabled + spike flag; refuses GMRS."""
        reason = self.blocked_reason()
        if reason == "disabled":
            raise ArcModuleError("Arc is disabled")
        if reason == "gmrs_wireline_forbidden":
            raise ArcModuleError("GMRS mode refuses Arc voice interconnect")
        if not self.spike_loopback:
            raise ArcModuleError("arc_spike_loopback is off")
        return _run_lan_loopback_spike()


def _run_lan_loopback_spike() -> str:
    path = ROOT / "spikes" / "arc_lan_loopback_spike.py"
    mod_name = "arc_lan_loopback_spike"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ArcModuleError("Arc LAN loopback spike is missing")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    result = mod.run()
    if not isinstance(result, str) or not result.startswith("arc lan loopback ok"):
        raise ArcModuleError(f"unexpected spike result: {result!r}")
    return result
