"""Arc ↔ AllStar gateway (research / #393).

Separate optional module — translates only. Never owns GPIO/PTT.

Phase 1: config flag + status API.
Phase 2: localhost Arc ↔ USRP lab bridge (no RF).
Phase 3: KEYUP/media both ways, GMRS refuse, unkey-on-path-death.
Phase 4: Optional AMI ilink connect/disconnect mirror (audited; default off).
Phase 5: Operator docs + dashboard status row.

See docs/research/arc-allstar-gateway.md and docs/allstar.md.
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Mapping, Optional

from contracts.arc import ArcMediaPacket, parse_media_packet
from link.usrp import decode as decode_usrp

from .arc_allstar_ami import AmiLinkCommands, AmiMirrorPolicy, ArcAllStarAmiMirror
from .arc_allstar_translate import (
    TranslateState,
    arc_media_to_usrp,
    path_death as translate_path_death,
    usrp_to_arc_media,
)

GMRS_REFUSE = "gmrs_voice_refused"


class _Face(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: Callable[[bytes, tuple[str, int]], None]) -> None:
        self._on_datagram = on_datagram
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_datagram(data, addr)

    def sendto(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.transport is not None:
            self.transport.sendto(data, addr)

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None


class ArcAllStarGateway:
    """Optional Arc↔AllStar adapter: status + localhost translate lab + AMI mirror."""

    PHASE = 5  # Operator docs + dashboard; AMI/lab still default off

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
        self._state = TranslateState()
        self._arc_face: Optional[_Face] = None
        self._usrp_face: Optional[_Face] = None
        self._arc_peer: Optional[tuple[str, int]] = None
        self._usrp_node: Optional[tuple[str, int]] = None
        self._running = False
        self._error: Optional[str] = None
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
        self.refresh_ami_policy()
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "wired": self._running,
            "wanted": self.wanted(),
            "refused": refused,
            "running": self._running,
            "error": self._error,
            "arc_keyed": self._state.arc_keyed,
            "usrp_keyed": self._state.usrp_keyed,
            "ami": self._ami.status(),
            "note": (
                "Phase 5: USRP lab + optional AMI ilink mirror (default off; "
                "no rpt fun/DTMF). Never owns PTT/GPIO. See docs/allstar.md."
                if refused is None
                else "GMRS mode refuses Arc↔AllStar voice gateway (ADR 0010)."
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
        """Bind Arc + USRP UDP faces and translate between them (no RF / no GPIO)."""
        if self.gmrs_mode:
            self._error = GMRS_REFUSE
            raise RuntimeError(GMRS_REFUSE)
        if self._running:
            await self.stop()

        self._state = TranslateState(
            session_id=session_id & 0xFFFFFFFF,
            from_site_id=from_site_id & 0xFFFFFFFF,
            talkgroup_id=talkgroup_id & 0xFFFFFFFF,
        )
        self._arc_peer = arc_peer
        self._usrp_node = usrp_node
        self._error = None

        loop = asyncio.get_running_loop()
        arc_face = _Face(self._on_arc_datagram)
        usrp_face = _Face(self._on_usrp_datagram)
        try:
            await loop.create_datagram_endpoint(lambda: arc_face, local_addr=arc_listen)
            await loop.create_datagram_endpoint(lambda: usrp_face, local_addr=usrp_listen)
        except OSError as exc:
            arc_face.close()
            usrp_face.close()
            self._error = str(exc)
            raise

        self._arc_face = arc_face
        self._usrp_face = usrp_face
        self._running = True
        return {
            "arc_listen": arc_face.transport.get_extra_info("sockname") if arc_face.transport else None,
            "usrp_listen": usrp_face.transport.get_extra_info("sockname") if usrp_face.transport else None,
        }

    def _on_arc_datagram(self, data: bytes, _addr: tuple[str, int]) -> None:
        media = parse_media_packet(data)
        if media is None or self._usrp_face is None or self._usrp_node is None:
            return
        out = arc_media_to_usrp(media, self._state)
        if out is not None:
            self._usrp_face.sendto(out, self._usrp_node)

    def _on_usrp_datagram(self, data: bytes, _addr: tuple[str, int]) -> None:
        packet = decode_usrp(data)
        if packet is None or self._arc_face is None or self._arc_peer is None:
            return
        media = usrp_to_arc_media(packet, self._state)
        if media is not None:
            self._arc_face.sendto(media.pack(), self._arc_peer)

    def path_death(self) -> tuple[list[bytes], list[ArcMediaPacket]]:
        """Unkey both faces (auth fail / peer gone / lab teardown)."""
        usrp_out, arc_out = translate_path_death(self._state)
        if self._running:
            if self._usrp_face is not None and self._usrp_node is not None:
                for raw in usrp_out:
                    self._usrp_face.sendto(raw, self._usrp_node)
            if self._arc_face is not None and self._arc_peer is not None:
                for media in arc_out:
                    self._arc_face.sendto(media.pack(), self._arc_peer)
        return usrp_out, arc_out

    async def stop(self) -> None:
        if self._running:
            self.path_death()
        if self._arc_face is not None:
            self._arc_face.close()
            self._arc_face = None
        if self._usrp_face is not None:
            self._usrp_face.close()
            self._usrp_face = None
        self._arc_peer = None
        self._usrp_node = None
        self._running = False


def gateway_status(config: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    return ArcAllStarGateway(config).status()
