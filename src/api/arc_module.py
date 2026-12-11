"""API-side Arc link module (ADR 0011, issue #393).

Disabled by default. Never owns GPIO/PTT. When enabled with pinned peer(s) and
listen port, starts UDP + Noise XX (`api.arc_noise`); after handshake, inbound ARC1
KEYUP/END feed the core via `link_event`, LPCM/Opus NB mixes through `set_arc`,
and radio audio is encoded back to every session-ready peer. Optional self-hosted
ARCR relay fans ciphertext to talkgroup members (never decrypts; never owns PTT).

Spike loopback remains an admin self-check behind `arc_spike_loopback`.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Union

from audio_io.patch import LinkAudio
from controller.config.facets.arc import (
    ArcPeerPin,
    coerce_arc_peers,
    coerce_deny_pubkey_hashes,
    coerce_deny_site_ids,
)

from .arc_allstar_gateway import ArcAllStarGateway
from .arc_dmr_gateway import ArcDmrGateway
from .arc_echolink_gateway import ArcEchoLinkGateway
from .arc_hub import ArcHubPeerSpec, ArcUdpHub
from .arc_link_aggregate import ArcAggregateSink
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
        self._sessions: list[ArcPeerSession] = []
        self._session_keys: list[str] = []
        self._aggregate: Optional[ArcAggregateSink] = None
        self._transport: Optional[Union[ArcUdpTransport, ArcUdpHub]] = None
        self._relay: Optional[ArcRelayServer] = None
        self._link: Optional[LinkAudio] = None
        self._meshtastic = ArcMeshtasticBridge(config, on_telemetry=self._on_meshtastic_telemetry)
        self._allstar_gateway = ArcAllStarGateway(config)
        self._dmr_gateway = ArcDmrGateway(config)
        self._echolink_gateway = ArcEchoLinkGateway(config)
        # Last successfully bound lab endpoint key per gateway (ADR 0013).
        self._lab_bindings: dict[str, tuple[str, str, str]] = {}
        if service is not None:
            self._rebuild_sessions()

    def attach_service(self, service: Any) -> None:
        self._service = service
        prev_host = self._peer.peer_host if self._peer is not None else ""
        prev_port = self._peer.peer_port if self._peer is not None else 0
        self._rebuild_sessions()
        if self._peer is not None and prev_host and prev_port > 0:
            self._peer.configure_peer(prev_host, prev_port)

    def _rebuild_sessions(self) -> None:
        """Build one ArcPeerSession per dialable peer (or a single placeholder)."""
        if self._service is None:
            self._peer = None
            self._sessions = []
            self._session_keys = []
            self._aggregate = None
            return
        dialable = self.dialable_peers()
        self._aggregate = ArcAggregateSink(self._service)
        self._sessions = []
        self._session_keys = []
        if not dialable:
            sink = self._aggregate.bind("primary")
            session = ArcPeerSession(sink)
            self._sessions = [session]
            self._session_keys = ["primary"]
            self._peer = session
            return
        for index, pin in enumerate(dialable):
            key = self._peer_key(pin, index)
            session = ArcPeerSession(self._aggregate.bind(key))
            self._sessions.append(session)
            self._session_keys.append(key)
        self._peer = self._sessions[0]

    @staticmethod
    def _peer_key(pin: ArcPeerPin, index: int) -> str:
        if pin.host and pin.port > 0:
            return f"{pin.host}:{pin.port}"
        if pin.site_id > 0:
            return f"site:{pin.site_id}"
        return f"peer:{index}"

    def _on_meshtastic_telemetry(self, snapshot: dict[str, Any]) -> None:
        """Rate-limited peer emit when Arc session is ready (phase 3)."""
        dialable = self.dialable_peers()
        for index, session in enumerate(self._sessions):
            peer_site = dialable[index].site_id if index < len(dialable) else self.peer_site_id
            session.maybe_emit_meshtastic(snapshot, peer_site_id=peer_site)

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

    def dialable_peers(self) -> list[ArcPeerPin]:
        """Enabled peers we can open a pairwise session for."""
        via_relay = (
            bool(self.outbound_relay_host)
            and self.outbound_relay_port > 0
            and self.site_id > 0
        )
        out: list[ArcPeerPin] = []
        for peer in self.configured_peers():
            if not peer.enabled:
                continue
            if via_relay and peer.site_id > 0:
                out.append(peer)
            elif peer.host and peer.port > 0:
                out.append(peer)
        return out

    def primary_peer(self) -> Optional[ArcPeerPin]:
        """First dialable peer (legacy primary)."""
        dialable = self.dialable_peers()
        return dialable[0] if dialable else None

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

    @property
    def deny_site_ids(self) -> list[int]:
        try:
            return coerce_deny_site_ids(self._field("arc_deny_site_ids", []) or [])
        except TypeError:
            return []

    @property
    def deny_pubkey_hashes(self) -> list[str]:
        try:
            return coerce_deny_pubkey_hashes(self._field("arc_deny_pubkey_hashes", []) or [])
        except TypeError:
            return []

    @property
    def degraded_loss_ratio(self) -> float:
        try:
            return max(0.0, min(1.0, float(self._field("arc_degraded_loss_ratio", 0.2) or 0.2)))
        except (TypeError, ValueError):
            return 0.2

    @property
    def degraded_jitter_ms(self) -> float:
        try:
            return max(0.0, float(self._field("arc_degraded_jitter_ms", 100.0) or 100.0))
        except (TypeError, ValueError):
            return 100.0

    @property
    def handshake_rate_limit(self) -> int:
        try:
            return max(1, int(self._field("arc_handshake_rate_limit", 10) or 10))
        except (TypeError, ValueError):
            return 10

    @property
    def media_rate_limit(self) -> int:
        try:
            return max(1, int(self._field("arc_media_rate_limit", 75) or 75))
        except (TypeError, ValueError):
            return 75

    @property
    def accept_dtmf_from_link(self) -> bool:
        return bool(self._field("arc_accept_dtmf_from_link", False))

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
        if not (
            bool(self.outbound_relay_host)
            and self.outbound_relay_port > 0
            and self.site_id > 0
        ):
            return False
        return any(pin.site_id > 0 for pin in self.dialable_peers()) or self.peer_site_id > 0

    def transport_wanted(self) -> bool:
        if not self.active or self.listen_port <= 0:
            return False
        return bool(self.dialable_peers())

    def relay_wanted(self) -> bool:
        return self.active and self.relay_enabled and self.relay_listen_port > 0

    def _live_by_key(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for key, session in zip(self._session_keys, self._sessions):
            out[key] = session.status()
        return out

    def status(self) -> dict[str, Any]:
        reason = self.blocked_reason()
        lives = self._live_by_key()
        any_linked = any(live.get("linked") for live in lives.values())
        any_keyed = any(live.get("keyed") for live in lives.values())
        any_ready = any(live.get("session_ready") for live in lives.values())
        any_degraded = any(live.get("degraded") for live in lives.values())
        link_state = "down"
        if any_linked or any_ready:
            link_state = "degraded" if any_degraded else "up"
        if any_keyed:
            link_state = "keyed"
        configured = self.configured_peers()
        dialable = self.dialable_peers()
        dialable_keys = {self._peer_key(pin, i) for i, pin in enumerate(dialable)}
        primary_key = self._peer_key(dialable[0], 0) if dialable else None
        peers: list[dict[str, Any]] = []
        for index, pin in enumerate(configured):
            key = self._peer_key(pin, index)
            is_primary = primary_key is not None and key == primary_key
            row: dict[str, Any] = {
                "index": index,
                "key": key,
                "label": pin.label or None,
                "enabled": pin.enabled,
                "peer_host": pin.host,
                "peer_port": pin.port,
                "peer_site_id": pin.site_id,
                "primary": is_primary,
                "configured": True,
                "dialable": key in dialable_keys and pin.enabled,
                "session_ready": False,
                "linked": False,
                "keyed": False,
            }
            if pin.static_pubkey:
                row["peer_pin_configured"] = True
            live = lives.get(key)
            if live and (live.get("peer_host") or live.get("linked") or live.get("session_ready")):
                row = {**row, **live, "index": index, "key": key, "primary": is_primary, "configured": True}
            peers.append(row)
        if not peers:
            live = self._peer.status() if self._peer else None
            if live and (live.get("peer_host") or live.get("linked") or live.get("session_ready")):
                peers = [live]
        primary_live = lives.get(primary_key) if primary_key else (self._peer.status() if self._peer else None)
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
            "ready_peers": sum(1 for live in lives.values() if live.get("session_ready")),
            "peer_sessions": len(self._sessions),
            "deny_site_ids": self.deny_site_ids,
            "deny_pubkey_hashes": self.deny_pubkey_hashes,
            "accept_dtmf_from_link": self.accept_dtmf_from_link,
            "handshake_rate_limit": self.handshake_rate_limit,
            "media_rate_limit": self.media_rate_limit,
            "node_id": LINK_ARC_NODE,
            "started": self._started and reason is None,
            "blocked_reason": reason,
            "site_static_key_set": bool(self.site_static_key),
            "peers": peers,
            "transport": self._transport.status() if self._transport else None,
            "relay": self._relay.status() if self._relay else None,
            "meshtastic": self._meshtastic.status(),
            "allstar_gateway": self._allstar_gateway.status(),
            "dmr_gateway": self._dmr_gateway.status(),
            "echolink_gateway": self._echolink_gateway.status(),
        }
        if primary_live:
            for field in (
                "local_fingerprint",
                "noise_pattern",
                "opus_nb",
                "opus_wb",
                "joined_talkgroup_id",
            ):
                if field in primary_live and field not in out:
                    out[field] = primary_live[field]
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

    def reconcile_gateway_link_audio(self) -> None:
        """Attach/detach dedicated LinkAudio buses from gateway enable flags (ADR 0012).

        When ``arc_*_gateway_enabled`` is on and GMRS does not refuse, register the
        gateway's mixer slot on the live engine. Safe to call from the Arc reconcile loop.
        """
        service = self._service
        if service is None:
            return
        rate = self._sample_rate()
        for gateway in (self._allstar_gateway, self._dmr_gateway, self._echolink_gateway):
            if gateway.wanted():
                try:
                    gateway.attach_link_audio(service, rate)
                except RuntimeError as exc:
                    _logger.warning("arc.gateway_link_audio_refused: %s", exc)
            else:
                gateway.detach_link_audio()

    def _lab_endpoint_key(self, prefix: str) -> Optional[tuple[str, str, str]]:
        """Return (listen, node, arc_peer) strings when node + arc_peer are set."""
        from .arc_usrp_lab import parse_host_port

        node = str(self._field(f"arc_{prefix}_lab_usrp_node", "") or "").strip()
        peer = str(self._field(f"arc_{prefix}_lab_arc_peer", "") or "").strip()
        if parse_host_port(node) is None or parse_host_port(peer) is None:
            return None
        listen = str(self._field(f"arc_{prefix}_lab_usrp_listen", "") or "").strip()
        if listen and parse_host_port(listen) is None:
            return None
        return (listen, node, peer)

    async def reconcile_gateway_labs(self) -> None:
        """Start/stop USRP translate labs from config endpoints (ADR 0013).

        Enable alone does not open sockets — ``lab_usrp_node`` and ``lab_arc_peer``
        must be non-empty ``host:port``. Empty clears / stops. GMRS refuse skips.
        Idempotent when the binding key is unchanged and the lab is already running.
        """
        from .arc_usrp_lab import parse_host_port

        service = self._service
        rate = self._sample_rate()
        gateways = (
            ("allstar", self._allstar_gateway),
            ("dmr", self._dmr_gateway),
            ("echolink", self._echolink_gateway),
        )
        for prefix, gateway in gateways:
            key = self._lab_endpoint_key(prefix) if gateway.wanted() else None
            running = bool(gateway.status().get("running"))
            if key is None:
                if running or prefix in self._lab_bindings:
                    await gateway.stop()
                    self._lab_bindings.pop(prefix, None)
                continue
            if running and self._lab_bindings.get(prefix) == key:
                continue
            listen_raw, node_raw, peer_raw = key
            usrp_node = parse_host_port(node_raw)
            arc_peer = parse_host_port(peer_raw)
            assert usrp_node is not None and arc_peer is not None
            usrp_listen = parse_host_port(listen_raw) if listen_raw else ("127.0.0.1", 0)
            if usrp_listen is None:
                usrp_listen = ("127.0.0.1", 0)
            try:
                await gateway.start_lab(
                    usrp_listen=usrp_listen,
                    arc_peer=arc_peer,
                    usrp_node=usrp_node,
                    session_id=self.site_id or 1,
                    from_site_id=self.site_id or 1,
                    talkgroup_id=self.talkgroup_id,
                    service=service,
                    sample_rate=rate,
                )
                self._lab_bindings[prefix] = key
            except Exception as exc:  # noqa: BLE001 — keep reconcile loop alive
                _logger.warning("arc.gateway_lab_start_failed gateway=%s error=%s", prefix, exc)
                self._lab_bindings.pop(prefix, None)

    def _wanted_session_keys(self) -> list[str]:
        dialable = self.dialable_peers()
        if not dialable:
            return ["primary"]
        return [self._peer_key(pin, index) for index, pin in enumerate(dialable)]

    def start(self) -> None:
        reason = self.blocked_reason()
        if reason == "disabled":
            self._started = False
            for session in self._sessions:
                session.reset()
            return
        if reason == "gmrs_wireline_forbidden":
            self._started = False
            for session in self._sessions:
                session.reset()
            _logger.info("arc.refused_gmrs site_id=%s", self.site_id)
            return
        # Reconcile calls start() every few seconds. Rebuilding sessions each
        # time orphaned the live hub/transport peers (handshake stayed up,
        # module ready_peers dropped to 0). Keep sessions when peer keys match.
        wanted = self._wanted_session_keys()
        if not (self._sessions and self._session_keys == wanted):
            self._rebuild_sessions()
        self._started = True
        dialable = self.dialable_peers()
        for session, pin in zip(self._sessions, dialable):
            if self.via_outbound_relay() and pin.site_id > 0:
                session.configure_peer(self.outbound_relay_host, self.outbound_relay_port)
            elif pin.host and pin.port > 0:
                session.configure_peer(pin.host, pin.port)
        if not dialable and self._peer is not None and self.peer_host and self.peer_port > 0:
            self._peer.configure_peer(self.peer_host, self.peer_port)

    def stop(self) -> None:
        self._started = False
        for session in self._sessions:
            session.reset()

    def _attach_mixer(self) -> None:
        if not self._sessions:
            return
        rate = self._sample_rate()
        self._link = LinkAudio(rate)
        dialable = self.dialable_peers()
        for index, session in enumerate(self._sessions):
            pin = dialable[index] if index < len(dialable) else None
            session.rx_gain_db = self.rx_gain_db
            session.rx_ceiling = self.rx_ceiling
            session.configure_identity(self.site_id, talkgroup_id=self.talkgroup_id)
            session.configure_presence(self.presence_enabled)
            session.configure_policy(
                accept_dtmf_from_link=self.accept_dtmf_from_link,
                degraded_loss_ratio=self.degraded_loss_ratio,
                degraded_jitter_ms=self.degraded_jitter_ms,
                media_rate_limit=self.media_rate_limit,
                peer_site_id=pin.site_id if pin is not None else self.peer_site_id,
                deny_site_ids=self.deny_site_ids,
                deny_pubkey_hashes=self.deny_pubkey_hashes,
            )
            session.attach_audio(self._link, rate)
            session.set_tx_codec(self.tx_codec)
        output = getattr(self._service, "audio_output", None) if self._service is not None else None
        if output is not None and hasattr(output, "set_arc"):
            output.set_arc(self._link)

    def _detach_mixer(self) -> None:
        rate = self._sample_rate()
        for session in self._sessions:
            session.attach_audio(None, rate)
        output = getattr(self._service, "audio_output", None) if self._service is not None else None
        if output is not None and hasattr(output, "set_arc"):
            output.set_arc(None)
        self._link = None

    async def start_transport(self) -> None:
        """Bind UDP and begin Noise for every dialable peer on one listen port."""
        await self.stop_transport()
        if not self.transport_wanted():
            return
        wanted = self._wanted_session_keys()
        if not (self._sessions and self._session_keys == wanted):
            self._rebuild_sessions()
        dialable = self.dialable_peers()
        if not dialable or not self._sessions:
            return
        self._attach_mixer()
        if len(dialable) == 1 and len(self._sessions) == 1:
            pin = dialable[0]
            peer = self._sessions[0]
            if self.via_outbound_relay() and pin.site_id > 0:
                peer.configure_peer(self.outbound_relay_host, self.outbound_relay_port)
            else:
                peer.configure_peer(pin.host, pin.port)
            transport: Union[ArcUdpTransport, ArcUdpHub] = ArcUdpTransport(
                peer,
                listen_host="0.0.0.0",
                listen_port=self.listen_port,
                peer_host=pin.host,
                peer_port=pin.port,
                initiator=self.noise_initiator,
                local_site_id=self.site_id,
                peer_site_id=pin.site_id or self.peer_site_id,
                outbound_relay_host=self.outbound_relay_host,
                outbound_relay_port=self.outbound_relay_port,
                noise_pattern=self.noise_pattern,
                local_static_key=self.site_static_key or None,
                peer_static_pubkey=pin.static_pubkey or self.peer_static_pubkey or None,
                handshake_rate_limit=self.handshake_rate_limit,
            )
        else:
            specs = [
                ArcHubPeerSpec(
                    key=self._session_keys[index],
                    host=pin.host,
                    port=pin.port,
                    peer_site_id=pin.site_id,
                    static_pubkey=pin.static_pubkey or None,
                    label=pin.label,
                    session=self._sessions[index],
                )
                for index, pin in enumerate(dialable)
                if index < len(self._sessions)
            ]
            transport = ArcUdpHub(
                specs,
                listen_host="0.0.0.0",
                listen_port=self.listen_port,
                initiator=self.noise_initiator,
                local_site_id=self.site_id,
                outbound_relay_host=self.outbound_relay_host,
                outbound_relay_port=self.outbound_relay_port,
                noise_pattern=self.noise_pattern,
                local_static_key=self.site_static_key or None,
                shared_link=self._link,
                handshake_rate_limit=self.handshake_rate_limit,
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
        if ready and not self.dialable_peers() and not self._peer.peer_configured():
            if not (self.peer_host and self.peer_port > 0):
                raise ArcModuleError("pinned peer host/port not configured")
        dialable = self.dialable_peers()
        if dialable and self._sessions:
            for session, pin in zip(self._sessions, dialable):
                if self.via_outbound_relay() and pin.site_id > 0:
                    session.configure_peer(self.outbound_relay_host, self.outbound_relay_port)
                else:
                    session.configure_peer(pin.host, pin.port)
                session.mark_session_ready(ready)
            return
        self._peer.configure_peer(self.peer_host, self.peer_port)
        self._peer.mark_session_ready(ready)

    def ingest_media_datagram(self, data: bytes, source: tuple[str, int]) -> bool:
        if not self.active:
            return False
        for session in self._sessions:
            if session.handle_datagram(data, source) is not None:
                return True
        return False

    def tick(self) -> None:
        for session in self._sessions:
            session.tick_unkey_watchdog()
            if session.session_ready:
                denied = session.check_deny()
                if denied:
                    session._request_disconnect(denied)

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
