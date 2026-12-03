"""API-side Arc link scaffold (ADR 0011, issue #393).

Disabled by default. Never owns GPIO/PTT. Peer sessions and `link_event` /
`RemoteKeyed` wiring are later slices. The optional spike flag only runs the
existing localhost spikes for self-check — still off-air.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

_logger = logging.getLogger("moreopenrepeater.arc")

ROOT = Path(__file__).resolve().parents[2]


class ArcModuleError(Exception):
    """Operator-facing Arc scaffold failure (config / spike), not RF."""


class ArcModule:
    """Optional Arc interconnect module living beside AllStar/DMR in the API."""

    def __init__(self, config: Callable[[], Mapping[str, Any] | Any]) -> None:
        """`config` returns the current repeater config (flat attrs or Mapping)."""
        self._config = config
        self._started = False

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
        return {
            "enabled": self.enabled,
            "active": reason is None,
            "site_id": self.site_id,
            "spike_loopback": self.spike_loopback,
            "link_state": "down",
            "started": self._started and reason is None,
            "blocked_reason": reason,
            "peers": [],
        }

    def start(self) -> None:
        """Mark the module started when enabled and not GMRS-blocked. No sockets yet."""
        reason = self.blocked_reason()
        if reason == "disabled":
            self._started = False
            return
        if reason == "gmrs_wireline_forbidden":
            self._started = False
            _logger.info("arc.refused_gmrs", extra={"arc_site_id": self.site_id})
            return
        self._started = True

    def stop(self) -> None:
        self._started = False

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
