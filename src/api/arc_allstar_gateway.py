"""Arc ↔ AllStar gateway scaffold (research / #393).

Separate optional module — translates only. Never owns GPIO/PTT. Production
wiring stays deferred; see docs/research/arc-allstar-gateway.md.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional


class ArcAllStarGateway:
    """Placeholder status surface for a future Arc↔AllStar adapter."""

    PHASE = 0  # research / scaffold only

    def __init__(self, config: Mapping[str, Any] | None = None) -> None:
        self._config = dict(config or {})

    @property
    def enabled(self) -> bool:
        return bool(self._config.get("arc_allstar_gateway_enabled", False))

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "note": (
                "Scaffold only. Translate Arc media/control ↔ AllStar USRP/"
                "LinkAudio later; never own PTT."
            ),
            "wired": False,
        }

    def wanted(self) -> bool:
        return False


def gateway_status(config: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    return ArcAllStarGateway(config).status()
