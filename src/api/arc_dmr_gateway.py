"""Arc ↔ DMR gateway (research / #393 / ADR 0012).

Separate optional module — translates only. Never owns GPIO/PTT.
Phase 1: config flag + status API (default off).
Phase 2–3: localhost Arc ↔ USRP lab (DVSwitch-shaped face; no RF).
Phase 4: Optional audited talkgroup connect/disconnect mirror (default off).
Phase 5: Operator docs + dashboard status card.

See docs/research/arc-dmr-gateway.md and docs/dmr.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from contracts.arc import ArcMediaPacket

from .arc_link_mirror import ArcLinkMirror, LinkMirrorPolicy, LinkTargetCommands
from .arc_usrp_lab import UsrpTranslateLab

GMRS_REFUSE = "gmrs_voice_refused"


class ArcDmrGateway:
    """Optional Arc↔DMR adapter: lab + audited talkgroup link mirror."""

    PHASE = 5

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
        self._link_client: Optional[LinkTargetCommands] = None
        self._link = ArcLinkMirror(policy=self._link_policy())

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._config()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    def _link_policy(self) -> LinkMirrorPolicy:
        raw_map = self._field("arc_dmr_talkgroup_map", {}) or {}
        talkgroup_to_target: dict[int, str] = {}
        if isinstance(raw_map, Mapping):
            for key, value in raw_map.items():
                try:
                    talkgroup_to_target[int(key)] = str(value).strip()
                except (TypeError, ValueError):
                    continue
        return LinkMirrorPolicy(
            enabled=bool(self._field("arc_dmr_link_mirror", False)),
            allow_disconnect_all=bool(self._field("arc_dmr_allow_disconnect_all", False)),
            talkgroup_to_target=talkgroup_to_target,
            require_echolink_node=False,
            profile="openarc.dmr.v0",
        )

    def refresh_link_policy(self) -> None:
        self._link = ArcLinkMirror(policy=self._link_policy(), client=self._link_client)

    def attach_link(self, client: LinkTargetCommands | None) -> None:
        """Inject DMR bridge/lab fake. Never opens DVSwitch by itself."""
        self._link_client = client
        self.refresh_link_policy()

    @property
    def link(self) -> ArcLinkMirror:
        return self._link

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
        lab = self._lab.status_fields()
        self.refresh_link_policy()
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
            "profile": "openarc.dmr.v0",
            "link_audio": "dedicated",
            "link": self._link.status(),
            "note": (
                "Phase 5: USRP lab + optional talkgroup link mirror (default off). "
                "Dedicated LinkAudio when wired (ADR 0012). Never owns PTT/GPIO. "
                "See docs/dmr.md."
                if refused is None
                else "GMRS mode refuses Arc↔DMR voice gateway (ADR 0010)."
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
    return ArcDmrGateway(config).status()
