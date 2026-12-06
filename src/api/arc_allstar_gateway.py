"""Arc ↔ AllStar gateway (research / #393).

Separate optional module — translates only. Never owns GPIO/PTT.
Phase 1: config flag + status API. Media/KEYUP wiring stays deferred;
see docs/research/arc-allstar-gateway.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional


class ArcAllStarGateway:
    """Optional Arc↔AllStar adapter status surface (phase 1)."""

    PHASE = 1  # config + status; translate path not wired

    def __init__(
        self,
        config: Callable[[], Mapping[str, Any] | Any] | Mapping[str, Any] | None = None,
    ) -> None:
        if callable(config):
            self._config = config
        elif config is None:
            self._config = lambda: {}
        else:
            frozen = dict(config)
            self._config = lambda: frozen

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._config()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_allstar_gateway_enabled", False))

    def status(self) -> dict[str, Any]:
        enabled = self.enabled
        return {
            "enabled": enabled,
            "phase": self.PHASE,
            "wired": False,
            "note": (
                "Phase 1: config + status only. Translate Arc media/control ↔ "
                "AllStar USRP/LinkAudio is not wired yet; never owns PTT."
            ),
        }

    def wanted(self) -> bool:
        # Phase 1 never starts a translate path.
        return False


def gateway_status(config: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    return ArcAllStarGateway(config).status()
