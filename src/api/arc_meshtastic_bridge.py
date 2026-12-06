"""Arc Meshtastic telemetry bridge — phase 1 status scaffold (#393).

Config + status only. Does not open serial/TCP, does not import the
`meshtastic` package, and never touches GPIO/PTT. Mapping into
`telemetry.report` lives in `contracts.arc_meshtastic` for later phases.
"""
from __future__ import annotations

import importlib.util
from typing import Any, Callable, Mapping


class ArcMeshtasticBridge:
    """Optional Meshtastic telemetry path beside Arc voice linking."""

    PHASE = 1

    def __init__(self, config: Callable[[], Mapping[str, Any] | Any]) -> None:
        self._config = config

    def _cfg(self) -> Any:
        return self._config()

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._cfg()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_meshtastic_enabled", False))

    @property
    def transport(self) -> str:
        value = str(self._field("arc_meshtastic_transport", "tcp") or "tcp").strip().lower()
        return value if value in ("tcp", "serial") else "tcp"

    @property
    def host(self) -> str:
        return str(self._field("arc_meshtastic_host", "") or "").strip()

    @property
    def port(self) -> int:
        try:
            return int(self._field("arc_meshtastic_port", 4403) or 4403) & 0xFFFF
        except (TypeError, ValueError):
            return 4403

    @property
    def serial_port(self) -> str:
        return str(self._field("arc_meshtastic_serial_port", "") or "").strip()

    def configured(self) -> bool:
        if self.transport == "serial":
            return bool(self.serial_port)
        return bool(self.host) and self.port > 0

    def status(self) -> dict[str, Any]:
        package_present = importlib.util.find_spec("meshtastic") is not None
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "transport": self.transport,
            "host": self.host,
            "port": self.port,
            "serial_port": self.serial_port,
            "configured": self.configured(),
            "connected": False,
            "hardware_open": False,
            "meshtastic_package": package_present,
            "last_telemetry": None,
            "note": (
                "Phase 1: config and status only. No radio open; telemetry emit is a later phase."
            ),
        }
