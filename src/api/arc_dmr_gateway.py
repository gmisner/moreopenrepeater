"""Arc ↔ DMR gateway (research / #393 / ADR 0012).

Separate optional module — translates only. Never owns GPIO/PTT.
Phase 1: config flag + status API (default off).

See docs/research/arc-dmr-gateway.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

GMRS_REFUSE = "gmrs_voice_refused"


class ArcDmrGateway:
    """Optional Arc↔DMR adapter status (DVSwitch USRP edge later)."""

    PHASE = 1  # Config + status; no lab translate yet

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
        return bool(self._field("arc_dmr_gateway_enabled", False))

    @property
    def gmrs_mode(self) -> bool:
        return bool(self._field("gmrs_mode", False))

    def refuse_reason(self) -> Optional[str]:
        if self.enabled and self.gmrs_mode:
            return GMRS_REFUSE
        return None

    def wanted(self) -> bool:
        return self.enabled and not self.gmrs_mode

    def status(self) -> dict[str, Any]:
        refused = self.refuse_reason()
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "wired": False,
            "wanted": self.wanted(),
            "refused": refused,
            "running": False,
            "profile": "openarc.dmr.v0",
            "link_audio": "dedicated",  # ADR 0012 — not shared Arc peer bus
            "note": (
                "Phase 1: status only. OpenArc DMR profile; dedicated LinkAudio "
                "when wired. Reuses DVSwitch USRP (ADR 0004). Never owns PTT/GPIO."
                if refused is None
                else "GMRS mode refuses Arc↔DMR voice gateway (ADR 0010)."
            ),
        }


def gateway_status(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return ArcDmrGateway(config).status()
