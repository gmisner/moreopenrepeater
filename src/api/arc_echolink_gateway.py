"""Arc ↔ EchoLink gateway (research / #393 / ADR 0012).

Separate optional module — translates only. Never owns GPIO/PTT.
Phase 1: config flag + status API (default off).
Phase 2–3: localhost Arc ↔ USRP lab (ASL-shaped face; no RF).

See docs/research/arc-echolink-gateway.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from contracts.arc import ArcMediaPacket

from .arc_usrp_lab import UsrpTranslateLab

GMRS_REFUSE = "gmrs_voice_refused"


class ArcEchoLinkGateway:
    """Optional Arc↔EchoLink adapter: status + localhost USRP translate lab."""

    PHASE = 3  # KEYUP/media lab + GMRS refuse + path-death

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
        self._lab = UsrpTranslateLab()

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._config()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_echolink_gateway_enabled", False))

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
        lab = self._lab.status_fields()
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "wired": lab["wired"],
            "wanted": self.wanted(),
            "refused": refused,
            "running": lab["running"],
            "error": lab["error"],
            "arc_keyed": lab["arc_keyed"],
            "usrp_keyed": lab["usrp_keyed"],
            "profile": "openarc.echolink.v0",
            "link_audio": "dedicated",
            "via": "asl_chan_echolink",
            "note": (
                "Phase 3: Arc↔USRP lab (ASL-shaped face; default off). Prefer "
                "chan_echolink for reach. Dedicated LinkAudio when wired "
                "(ADR 0012). Never owns PTT/GPIO."
                if refused is None
                else "GMRS mode refuses Arc↔EchoLink voice gateway (ADR 0010)."
            ),
        }

    async def start_lab(
        self,
        *,
        arc_listen: tuple[str, int] = ("127.0.0.1", 0),
        usrp_listen: tuple[str, int] = ("127.0.0.1", 0),
        arc_peer: tuple[str, int],
        usrp_node: tuple[str, int],
        session_id: int = 1,
        from_site_id: int = 1,
        talkgroup_id: int = 0,
    ) -> dict[str, Any]:
        """Bind Arc + USRP UDP faces (no RF / no GPIO)."""
        if self.gmrs_mode:
            raise RuntimeError(GMRS_REFUSE)
        return await self._lab.start(
            arc_listen=arc_listen,
            usrp_listen=usrp_listen,
            arc_peer=arc_peer,
            usrp_node=usrp_node,
            session_id=session_id,
            from_site_id=from_site_id,
            talkgroup_id=talkgroup_id,
        )

    def path_death(self) -> tuple[list[bytes], list[ArcMediaPacket]]:
        return self._lab.path_death()

    async def stop(self) -> None:
        await self._lab.stop()


def gateway_status(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return ArcEchoLinkGateway(config).status()
