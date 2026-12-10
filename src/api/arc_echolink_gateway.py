"""Arc ↔ EchoLink gateway (research / #393 / ADR 0012).

Separate optional module — translates only. Never owns GPIO/PTT.
Phase 1: config flag + status API (default off).
Phase 2–3: localhost Arc ↔ USRP lab (ASL-shaped face; no RF).
Phase 4: Optional audited EchoLink node connect/disconnect mirror (default off).
Phase 5: Operator docs + dashboard status card.
Phase 6: Dedicated LinkAudio mixer slot (ADR 0012; opt-in attach).

See docs/research/arc-echolink-gateway.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from contracts.arc import ArcMediaPacket

from .arc_gateway_link import ArcGatewayLinkAudio, set_arc_echolink_output
from .arc_link_mirror import ArcLinkMirror, LinkMirrorPolicy, LinkTargetCommands
from .arc_usrp_lab import UsrpTranslateLab
from .service import LINK_ARC_ECHOLINK_NODE

GMRS_REFUSE = "gmrs_voice_refused"


class ArcEchoLinkGateway:
    """Optional Arc↔EchoLink adapter: lab + audited ASL EchoLink node mirror + LinkAudio."""

    PHASE = 6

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
        self._gateway_link = ArcGatewayLinkAudio(
            node_id=LINK_ARC_ECHOLINK_NODE,
            set_output=set_arc_echolink_output,
        )
        self._lab = UsrpTranslateLab(self._gateway_link)
        self._link_client: Optional[LinkTargetCommands] = None
        self._link = ArcLinkMirror(policy=self._link_policy())

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._config()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    def _link_policy(self) -> LinkMirrorPolicy:
        raw_map = self._field("arc_echolink_talkgroup_map", {}) or {}
        talkgroup_to_target: dict[int, str] = {}
        if isinstance(raw_map, Mapping):
            for key, value in raw_map.items():
                try:
                    talkgroup_to_target[int(key)] = str(value).strip()
                except (TypeError, ValueError):
                    continue
        return LinkMirrorPolicy(
            enabled=bool(self._field("arc_echolink_link_mirror", False)),
            allow_disconnect_all=bool(self._field("arc_echolink_allow_disconnect_all", False)),
            talkgroup_to_target=talkgroup_to_target,
            require_echolink_node=True,
            profile="openarc.echolink.v0",
        )

    def refresh_link_policy(self) -> None:
        self._link = ArcLinkMirror(policy=self._link_policy(), client=self._link_client)

    def attach_link(self, client: LinkTargetCommands | None) -> None:
        """Inject NodeLink-style client (or lab fake). Never opens AMI by itself."""
        self._link_client = client
        self.refresh_link_policy()

    @property
    def link(self) -> ArcLinkMirror:
        return self._link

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
            "profile": "openarc.echolink.v0",
            "link_audio": lab["link_audio"],
            "link_node_id": lab["link_node_id"],
            "via": "asl_chan_echolink",
            "link": self._link.status(),
            "note": (
                "Phase 6: USRP lab + optional EchoLink node mirror (3xxxxxx only) + "
                "dedicated LinkAudio attach (ADR 0012). Prefer ASL chan_echolink. "
                "Never owns PTT/GPIO."
                if refused is None
                else "GMRS mode refuses Arc↔EchoLink voice gateway (ADR 0010)."
            ),
        }

    def attach_link_audio(self, service: Any, sample_rate: int = 16000) -> None:
        if self.gmrs_mode:
            raise RuntimeError(GMRS_REFUSE)
        self._lab.attach_link_audio(self._gateway_link, service, sample_rate)

    def detach_link_audio(self) -> None:
        self._lab.detach_link_audio()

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
        service: Any = None,
        sample_rate: int = 16000,
    ) -> dict[str, Any]:
        """Bind Arc + USRP UDP faces (no GPIO). Pass `service` to attach LinkAudio."""
        if self.gmrs_mode:
            raise RuntimeError(GMRS_REFUSE)
        result = await self._lab.start(
            arc_listen=arc_listen,
            usrp_listen=usrp_listen,
            arc_peer=arc_peer,
            usrp_node=usrp_node,
            session_id=session_id,
            from_site_id=from_site_id,
            talkgroup_id=talkgroup_id,
        )
        if service is not None:
            self.attach_link_audio(service, sample_rate)
        return result

    def path_death(self) -> tuple[list[bytes], list[ArcMediaPacket]]:
        return self._lab.path_death()

    async def stop(self) -> None:
        await self._lab.stop()
        self.detach_link_audio()


def gateway_status(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return ArcEchoLinkGateway(config).status()
