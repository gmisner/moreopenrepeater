"""Arc ↔ AllStar gateway (research / #393).

Separate optional module — translates only. Never owns GPIO/PTT.

Phase 1: config flag + status API.
Phase 2: localhost Arc ↔ USRP lab bridge (no RF).
Phase 3: KEYUP/media both ways, GMRS refuse, unkey-on-path-death.
Phase 4: Optional AMI ilink connect/disconnect mirror (audited; default off).
Phase 5: Operator docs + dashboard status row.
Phase 6: Dedicated LinkAudio mixer slot (ADR 0012; opt-in attach).

See docs/research/arc-allstar-gateway.md and docs/allstar.md.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from contracts.arc import ArcMediaPacket

from .arc_allstar_ami import AmiLinkCommands, AmiMirrorPolicy, ArcAllStarAmiMirror
from .arc_gateway_link import ArcGatewayLinkAudio, set_arc_allstar_output
from .arc_usrp_lab import UsrpTranslateLab
from .service import LINK_ARC_ALLSTAR_NODE

GMRS_REFUSE = "gmrs_voice_refused"


class ArcAllStarGateway:
    """Optional Arc↔AllStar adapter: lab + AMI mirror + dedicated LinkAudio."""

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
            node_id=LINK_ARC_ALLSTAR_NODE,
            set_output=set_arc_allstar_output,
        )
        self._lab = UsrpTranslateLab(self._gateway_link)
        self._ami_client: Optional[AmiLinkCommands] = None
        self._ami = ArcAllStarAmiMirror(policy=self._ami_policy())

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._config()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    def _ami_policy(self) -> AmiMirrorPolicy:
        raw_map = self._field("arc_allstar_ami_talkgroup_map", {}) or {}
        talkgroup_to_node: dict[int, str] = {}
        if isinstance(raw_map, Mapping):
            for key, value in raw_map.items():
                try:
                    talkgroup_to_node[int(key)] = str(value).strip()
                except (TypeError, ValueError):
                    continue
        return AmiMirrorPolicy(
            enabled=bool(self._field("arc_allstar_ami_mirror", False)),
            allow_disconnect_all=bool(self._field("arc_allstar_ami_allow_disconnect_all", False)),
            talkgroup_to_node=talkgroup_to_node,
        )

    def refresh_ami_policy(self) -> None:
        """Reload mirror policy from config (keeps any attached AMI client)."""
        self._ami = ArcAllStarAmiMirror(policy=self._ami_policy(), client=self._ami_client)

    def attach_ami(self, client: AmiLinkCommands | None) -> None:
        """Inject NodeLinkClient (or lab fake). Never opens AMI by itself."""
        self._ami_client = client
        self.refresh_ami_policy()

    @property
    def ami(self) -> ArcAllStarAmiMirror:
        return self._ami

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_allstar_gateway_enabled", False))

    @property
    def gmrs_mode(self) -> bool:
        return bool(self._field("gmrs_mode", False))

    def refuse_reason(self) -> Optional[str]:
        if self.enabled and self.gmrs_mode:
            return GMRS_REFUSE
        return None

    def wanted(self) -> bool:
        """Startable when enabled and GMRS does not refuse voice interconnect."""
        return self.enabled and not self.gmrs_mode

    def status(self) -> dict[str, Any]:
        refused = self.refuse_reason()
        lab = self._lab.status_fields()
        self.refresh_ami_policy()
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
            "link_audio": lab["link_audio"],
            "link_node_id": lab["link_node_id"],
            "ami": self._ami.status(),
            "note": (
                "Phase 6: USRP lab + optional AMI ilink mirror + dedicated LinkAudio "
                "attach (ADR 0012; default off; no rpt fun/DTMF). Never owns PTT/GPIO. "
                "See docs/allstar.md."
                if refused is None
                else "GMRS mode refuses Arc↔AllStar voice gateway (ADR 0010)."
            ),
        }

    def attach_link_audio(self, service: Any, sample_rate: int = 16000) -> None:
        """Opt-in: register dedicated LinkAudio on the core mixer."""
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
        """Bind Arc + USRP UDP faces and translate between them (no GPIO).

        Pass `service` to also attach the dedicated LinkAudio mixer slot.
        """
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
        """Unkey both faces (auth fail / peer gone / lab teardown)."""
        return self._lab.path_death()

    async def stop(self) -> None:
        await self._lab.stop()
        self.detach_link_audio()


def gateway_status(config: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    return ArcAllStarGateway(config).status()
