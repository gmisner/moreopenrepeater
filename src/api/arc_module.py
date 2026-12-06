"""API-side Arc link module (ADR 0011, issue #393).

Disabled by default. Never owns GPIO/PTT. When enabled with a pinned peer and
listen port, starts UDP + Noise XX (`api.arc_noise`); after handshake, inbound ARC1
KEYUP/END feed the core via `link_event`, LPCM/Opus NB mixes through `set_arc`,
and radio audio is encoded back to the pinned peer. Optional self-hosted ARCR
relay fans ciphertext to talkgroup members (never decrypts; never owns PTT).

Spike loopback remains an admin self-check behind `arc_spike_loopback`.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from audio_io.patch import LinkAudio
from controller.config.facets.arc import ArcPeerPin, coerce_arc_peers

from .arc_allstar_gateway import ArcAllStarGateway
from .arc_meshtastic_bridge import ArcMeshtasticBridge
from .arc_peer import ArcPeerSession
from .arc_relay import ArcRelayServer
from .arc_transport import ArcUdpTransport
from .service import LINK_ARC_NODE

_logger = logging.getLogger("moreopenrepeater.arc")

ROOT = Path(__file__).resolve().parents[2]


class ArcModuleError(Exception):
    """Operator-facing Arc failure (config / spike / peer), not RF."""


class ArcModule:
    """Optional Arc interconnect module living beside AllStar/DMR in the API."""

    def __init__(
        self,
        config: Callable[[], Mapping[str, Any] | Any],
        service: Any = None,
    ) -> None:
        self._config = config
        self._service = service
        self._started = False
        self._peer: Optional[ArcPeerSession] = None
        self._transport: Optional[ArcUdpTransport] = None
        self._relay: Optional[ArcRelayServer] = None
        self._link: Optional[LinkAudio] = None
        self._meshtastic = ArcMeshtasticBridge(config, on_telemetry=self._on_meshtastic_telemetry)
        self._allstar_gateway = ArcAllStarGateway(config)
        if service is not None:
            self._peer = ArcPeerSession(service)

    def attach_service(self, service: Any) -> None:
        self._service = service
        prev = self._peer
        self._peer = ArcPeerSession(service)
        if prev is not None and prev.peer_configured():
            self._peer.configure_peer(prev.peer_host, prev.peer_port)

    def _on_meshtastic_telemetry(self, snapshot: dict[str, Any]) -> None:
        """Rate-limited peer emit when Arc session is ready (phase 3)."""
        if self._peer is None:
            return
        self._peer.maybe_emit_meshtastic(snapshot, peer_site_id=self.peer_site_id)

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

    def configured_peers(self) -> list[ArcPeerPin]:
        """Peer pin table: ``arc_peers`` when set, else a single legacy row."""
        try:
            peers = coerce_arc_peers(self._field("arc_peers", []) or [])
        except TypeError:
            peers = []
        if peers:
            return peers
        host = str(self._field("arc_peer_host", "") or "").strip()
        try:
            port = int(self._field("arc_peer_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            port = 0
        try:
            site_id = int(self._field("arc_peer_site_id", 0) or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            site_id = 0
        pubkey = str(self._field("arc_peer_static_pubkey", "") or "").strip()
        if not host and port <= 0 and site_id <= 0 and not pubkey:
            return []
        return [
            ArcPeerPin(
                host=host,
                port=port,
                site_id=site_id,
                static_pubkey=pubkey,
                label="",
                enabled=True,
            )
        ]

    def primary_peer(self) -> Optional[ArcPeerPin]:
        """First enabled peer with a dialable host:port (or site_id for relay)."""
        for peer in self.configured_peers():
            if not peer.enabled:
                continue
            if peer.host and peer.port > 0:
                return peer
            if peer.site_id > 0:
                return peer
        return None

    @property
    def peer_host(self) -> str:
        primary = self.primary_peer()
        if primary is not None and primary.host:
            return primary.host
        return str(self._field("arc_peer_host", "") or "").strip()

    @property
    def peer_port(self) -> int:
        primary = self.primary_peer()
        if primary is not None and primary.port > 0:
            return primary.port
        try:
            return int(self._field("arc_peer_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def listen_port(self) -> int:
        try:
            return int(self._field("arc_listen_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def noise_initiator(self) -> bool:
        return bool(self._field("arc_noise_initiator", True))

    @property
    def noise_pattern(self) -> str:
        value = str(self._field("arc_noise_pattern", "xx") or "xx").strip().lower()
        return "ik" if value == "ik" else "xx"

    @property
    def site_static_key(self) -> str:
        return str(self._field("arc_site_static_key", "") or "").strip()

    @property
    def peer_static_pubkey(self) -> str:
        primary = self.primary_peer()
        if primary is not None and primary.static_pubkey:
            return primary.static_pubkey
        return str(self._field("arc_peer_static_pubkey", "") or "").strip()

    @property
    def talkgroup_id(self) -> int:
        try:
            return int(self._field("arc_talkgroup_id", 0) or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def presence_enabled(self) -> bool:
        return bool(self._field("arc_presence_enabled", True))

    @property
    def rx_gain_db(self) -> float:
        try:
            return float(self._field("arc_rx_gain_db", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def rx_ceiling(self) -> float:
        try:
            value = float(self._field("arc_rx_ceiling", 0.95) or 0.95)
        except (TypeError, ValueError):
            return 0.95
        return value if value > 0 else 0.95

    @property
    def relay_enabled(self) -> bool:
        return bool(self._field("arc_relay_enabled", False))

    @property
    def relay_listen_port(self) -> int:
        try:
            return int(self._field("arc_relay_listen_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def outbound_relay_host(self) -> str:
        return str(self._field("arc_outbound_relay_host", "") or "").strip()

    @property
    def outbound_relay_port(self) -> int:
        try:
            return int(self._field("arc_outbound_relay_port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def peer_site_id(self) -> int:
        primary = self.primary_peer()
        if primary is not None and primary.site_id > 0:
            return primary.site_id
        try:
            return int(self._field("arc_peer_site_id", 0) or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            return 0

    @property
    def tx_codec(self) -> str:
        value = str(self._field("arc_tx_codec", "opus_nb") or "opus_nb").strip().lower()
        if value in ("opus_nb", "opus_wb", "lpcm16_8k"):
            return value
        return "opus_nb"

    @property
    def gmrs_mode(self) -> bool:
        return bool(self._field("gmrs_mode", False))

    def _sample_rate(self) -> int:
        renderer = getattr(self._service, "renderer", None) if self._service is not None else None
        return getattr(renderer, "sample_rate", None) or 16000

    def blocked_reason(self) -> Optional[str]:
        if not self.enabled:
            return "disabled"
        if self.gmrs_mode:
            return "gmrs_wireline_forbidden"
        return None

    @property
    def active(self) -> bool:
        return self.blocked_reason() is None

    def via_outbound_relay(self) -> bool:
        return (
            bool(self.outbound_relay_host)
            and self.outbound_relay_port > 0
            and self.peer_site_id > 0
            and self.site_id > 0
        )

    def transport_wanted(self) -> bool:
        if not self.active or self.listen_port <= 0 or self._peer is None:
            return False
        if self.via_outbound_relay():
            return True
        return bool(self.peer_host) and self.peer_port > 0

    def relay_wanted(self) -> bool:
        return self.active and self.relay_enabled and self.relay_listen_port > 0

    def status(self) -> dict[str, Any]:
        reason = self.blocked_reason()
        live = self._peer.status() if self._peer else None
        link_state = "down"
        if live and live.get("linked"):
            link_state = "up"
        if live and live.get("keyed"):
            link_state = "keyed"
        configured = self.configured_peers()
        primary_index: Optional[int] = None
        for index, pin in enumerate(configured):
            if not pin.enabled:
                continue
            if (pin.host and pin.port > 0) or pin.site_id > 0:
                primary_index = index
                break
        peers: list[dict[str, Any]] = []
        for index, pin in enumerate(configured):
            is_primary = primary_index is not None and index == primary_index
            row: dict[str, Any] = {
                "index": index,
                "label": pin.label or None,
                "enabled": pin.enabled,
                "peer_host": pin.host,
                "peer_port": pin.port,
                "peer_site_id": pin.site_id,
                "primary": is_primary,
                "configured": True,
                "session_ready": False,
                "linked": False,
                "keyed": False,
            }
            if pin.static_pubkey:
                row["peer_pin_configured"] = True
            is_live = (
                live
                and is_primary
                and (live.get("peer_host") or live.get("linked") or live.get("session_ready"))
            )
            if is_live:
                row = {**row, **live, "index": index, "primary": True, "configured": True}
            peers.append(row)
        if not peers and live and (live.get("peer_host") or live.get("linked") or live.get("session_ready")):
            peers = [live]
        out = {
            "enabled": self.enabled,
            "active": reason is None,
            "site_id": self.site_id,
            "spike_loopback": self.spike_loopback,
            "peer_host": self.peer_host,
            "peer_port": self.peer_port,
            "listen_port": self.listen_port,
            "noise_initiator": self.noise_initiator,
            "noise_pattern": self.noise_pattern,
            "talkgroup_id": self.talkgroup_id,
            "presence_enabled": self.presence_enabled,
            "relay_enabled": self.relay_enabled,
            "relay_listen_port": self.relay_listen_port,
            "outbound_relay_host": self.outbound_relay_host,
            "outbound_relay_port": self.outbound_relay_port,
            "peer_site_id": self.peer_site_id,
            "via_outbound_relay": self.via_outbound_relay(),
            "tx_codec": self.tx_codec,
            "link_state": link_state,
            "node_id": LINK_ARC_NODE,
            "started": self._started and reason is None,
            "blocked_reason": reason,
            "site_static_key_set": bool(self.site_static_key),
            "peers": peers,
            "transport": self._transport.status() if self._transport else None,
            "relay": self._relay.status() if self._relay else None,
            "meshtastic": self._meshtastic.status(),
            "allstar_gateway": self._allstar_gateway.status(),
        }
        return out

    def meshtastic_status(self) -> dict[str, Any]:
        """Meshtastic bridge status (also nested under GET /api/arc)."""
        return self._meshtastic.status()

    def meshtastic_wanted(self) -> bool:
        return self._meshtastic.wanted()

    async def start_meshtastic(self) -> None:
        """Open the optional Meshtastic client in a background thread when wanted."""
        await self.stop_meshtastic()
        if not self.meshtastic_wanted():
            return
        self._meshtastic.start()

    async def stop_meshtastic(self) -> None:
        self._meshtastic.stop()

    def start(self) -> None:
        reason = self.blocked_reason()
        if reason == "disabled":
            self._started = False
            if self._peer:
                self._peer.reset()
            return
        if reason == "gmrs_wireline_forbidden":
            self._started = False
            if self._peer:
                self._peer.reset()
            _logger.info("arc.refused_gmrs site_id=%s", self.site_id)
            return
        self._started = True
        if self._peer:
            self._peer.configure_peer(self.peer_host, self.peer_port)

    def stop(self) -> None:
        self._started = False
        if self._peer:
            self._peer.reset()

    def _attach_mixer(self) -> None:
        if self._peer is None:
            return
        self._peer.rx_gain_db = self.rx_gain_db
        self._peer.rx_ceiling = self.rx_ceiling
        self._peer.configure_identity(self.site_id, talkgroup_id=self.talkgroup_id)
        self._peer.configure_presence(self.presence_enabled)
        rate = self._sample_rate()
        self._link = LinkAudio(rate)
        self._peer.attach_audio(self._link, rate)
        self._peer.set_tx_codec(self.tx_codec)
        output = getattr(self._service, "audio_output", None) if self._service is not None else None
        if output is not None and hasattr(output, "set_arc"):
            output.set_arc(self._link)

    def _detach_mixer(self) -> None:
        if self._peer is not None:
            self._peer.attach_audio(None, self._sample_rate())
        output = getattr(self._service, "audio_output", None) if self._service is not None else None
        if output is not None and hasattr(output, "set_arc"):
            output.set_arc(None)
        self._link = None

    async def start_transport(self) -> None:
        """Bind UDP and begin Noise when enabled with peer + listen port."""
        await self.stop_transport()
        if not self.transport_wanted() or self._peer is None:
            return
        if self.via_outbound_relay():
            self._peer.configure_peer(self.outbound_relay_host, self.outbound_relay_port)
        else:
            self._peer.configure_peer(self.peer_host, self.peer_port)
        self._attach_mixer()
        transport = ArcUdpTransport(
            self._peer,
            listen_host="0.0.0.0",
            listen_port=self.listen_port,
            peer_host=self.peer_host,
            peer_port=self.peer_port,
            initiator=self.noise_initiator,
            local_site_id=self.site_id,
            peer_site_id=self.peer_site_id,
            outbound_relay_host=self.outbound_relay_host,
            outbound_relay_port=self.outbound_relay_port,
            noise_pattern=self.noise_pattern,
            local_static_key=self.site_static_key or None,
            peer_static_pubkey=self.peer_static_pubkey or None,
        )
        await transport.start()
        self._transport = transport

    async def stop_transport(self) -> None:
        if self._transport is not None:
            await self._transport.stop()
            self._transport = None
        self._detach_mixer()

    async def start_relay(self) -> None:
        """Bind the ciphertext-only ARCR relay when enabled with a listen port."""
        await self.stop_relay()
        if not self.relay_wanted():
            return
        relay = ArcRelayServer(listen_port=self.relay_listen_port)
        await relay.start()
        self._relay = relay

    async def stop_relay(self) -> None:
        if self._relay is not None:
            await self._relay.stop()
            self._relay = None

    def mark_session_ready(self, ready: bool = True) -> None:
        if not self.active or self._peer is None:
            raise ArcModuleError("Arc is not active")
        if ready and not self._peer.peer_configured():
            raise ArcModuleError("pinned peer host/port not configured")
        self._peer.configure_peer(self.peer_host, self.peer_port)
        self._peer.mark_session_ready(ready)

    def ingest_media_datagram(self, data: bytes, source: tuple[str, int]) -> bool:
        if not self.active or self._peer is None:
            return False
        return self._peer.handle_datagram(data, source) is not None

    def tick(self) -> None:
        if self._peer:
            self._peer.tick_unkey_watchdog()

    def run_spike_loopback(self) -> str:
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
