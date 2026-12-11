from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Mapping, Sequence

"""ArcConfig: optional Arc inter-repeater link module (ADR 0011)."""

MAX_ARC_PEERS = 16


def coerce_deny_site_ids(value: object) -> list[int]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"arc_deny_site_ids must be a sequence, got {type(value)!r}")
    out: list[int] = []
    seen: set[int] = set()
    for entry in value:
        try:
            site_id = int(entry or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            continue
        if site_id <= 0 or site_id in seen:
            continue
        seen.add(site_id)
        out.append(site_id)
        if len(out) >= 256:
            break
    return out


def _normalize_fp(value: object) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch in "0123456789abcdef")


def coerce_deny_pubkey_hashes(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"arc_deny_pubkey_hashes must be a sequence, got {type(value)!r}")
    out: list[str] = []
    seen: set[str] = set()
    for entry in value:
        fp = _normalize_fp(entry)
        if len(fp) < 8 or fp in seen:
            continue
        seen.add(fp)
        out.append(fp)
        if len(out) >= 256:
            break
    return out


@dataclass(frozen=True)
class ArcPeerPin:
    """One dialable Arc peer pin (multi-peer table; #393)."""

    host: str = ""
    port: int = 0
    site_id: int = 0
    static_pubkey: str = ""
    label: str = ""
    enabled: bool = True

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> "ArcPeerPin":
        known = {f.name for f in fields(cls)}
        cleaned: dict[str, object] = {}
        for key, value in data.items():
            if key not in known:
                continue
            cleaned[key] = value
        host = str(cleaned.get("host", "") or "").strip()
        try:
            port = int(cleaned.get("port", 0) or 0) & 0xFFFF
        except (TypeError, ValueError):
            port = 0
        try:
            site_id = int(cleaned.get("site_id", 0) or 0) & 0xFFFFFFFF
        except (TypeError, ValueError):
            site_id = 0
        static_pubkey = str(cleaned.get("static_pubkey", "") or "").strip()
        label = str(cleaned.get("label", "") or "").strip()[:40]
        enabled = bool(cleaned.get("enabled", True))
        return cls(
            host=host,
            port=port,
            site_id=site_id,
            static_pubkey=static_pubkey,
            label=label,
            enabled=enabled,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "site_id": self.site_id,
            "static_pubkey": self.static_pubkey,
            "label": self.label,
            "enabled": self.enabled,
        }


def coerce_arc_peers(value: object) -> list[ArcPeerPin]:
    """Normalize wire/list/dataclass input into ``list[ArcPeerPin]``."""
    if value is None:
        return []
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TypeError(f"arc_peers must be a sequence, got {type(value)!r}")
    out: list[ArcPeerPin] = []
    for entry in value:
        if len(out) >= MAX_ARC_PEERS:
            break
        if isinstance(entry, ArcPeerPin):
            out.append(entry)
        elif isinstance(entry, Mapping):
            out.append(ArcPeerPin.from_mapping(entry))
        else:
            raise TypeError(f"arc peer entry must be a mapping, got {type(entry)!r}")
    return out


@dataclass(frozen=True)
class ArcConfig:
    # Off by default — no peer sockets, no link_event, no RF path.
    arc_enabled: bool = False
    # Issued u32 site id (0 = unset). Operators / club CA assign; not random mint.
    arc_site_id: int = 0
    # Feature flag: allow running localhost spikes for self-check. Still no peer mesh.
    arc_spike_loopback: bool = False
    # Pinned peer (empty / port 0 = no session even when enabled). Legacy single-peer
    # fields; when ``arc_peers`` is non-empty, the first enabled row is primary.
    arc_peer_host: str = ""
    arc_peer_port: int = 0
    # Local UDP listen for Arc media/control (0 = unset / do not bind).
    arc_listen_port: int = 0
    # Noise XX role for the pinned peer (one side must be initiator).
    arc_noise_initiator: bool = True
    # Noise pattern: xx (default) or ik when peer static pubkey is pinned.
    arc_noise_pattern: str = "xx"
    # Optional persistent local X25519 static private key (64 hex chars). Empty = ephemeral.
    # Never returned on GET /api/config, backups, or support bundles (ADR 0011 §10).
    arc_site_static_key: str = ""
    # Optional peer X25519 static public key (64 hex chars). Required for IK initiator.
    arc_peer_static_pubkey: str = ""
    # Soft limiter on Arc RX before the core mixer (ADR 0011).
    arc_rx_gain_db: float = 0.0
    arc_rx_ceiling: float = 0.95
    # Self-hosted ciphertext-only ARCR relay (talkgroup fanout). Off by default.
    arc_relay_enabled: bool = False
    arc_relay_listen_port: int = 0
    # Outbound dial-through-relay (peer Noise/media wrapped in ARCR).
    arc_outbound_relay_host: str = ""
    arc_outbound_relay_port: int = 0
    # Remote site id for ARCR to_site_id when dialing via relay.
    arc_peer_site_id: int = 0
    # Preferred talkgroup id advertised after session up (0 = none).
    arc_talkgroup_id: int = 0
    # Emit private presence.announce after Noise completes.
    arc_presence_enabled: bool = True
    # TX media codec preference: opus_nb (default), opus_wb, or lpcm16_8k.
    arc_tx_codec: str = "opus_nb"
    # Optional Meshtastic telemetry bridge (non-voice). Off by default; phase 1
    # is config + status only — no serial/TCP open until a later phase.
    arc_meshtastic_enabled: bool = False
    # Preferred client transport when phase 2 opens a radio: tcp | serial.
    arc_meshtastic_transport: str = "tcp"
    arc_meshtastic_host: str = ""
    arc_meshtastic_port: int = 4403
    arc_meshtastic_serial_port: str = ""
    # Multi-peer pin table (N rows). Empty = use legacy arc_peer_* only.
    arc_peers: list[ArcPeerPin] = field(default_factory=list)
    # Arc↔AllStar translate-only gateway (default off).
    arc_allstar_gateway_enabled: bool = False
    # Phase 4–5: mirror Arc link.* to AMI ilink (still default off; no rpt fun).
    arc_allstar_ami_mirror: bool = False
    arc_allstar_ami_allow_disconnect_all: bool = False
    # Arc↔DMR / Arc↔EchoLink translate-only gateways (ADR 0012; default off).
    arc_dmr_gateway_enabled: bool = False
    arc_dmr_link_mirror: bool = False
    arc_dmr_allow_disconnect_all: bool = False
    arc_echolink_gateway_enabled: bool = False
    arc_echolink_link_mirror: bool = False
    arc_echolink_allow_disconnect_all: bool = False
    # Lab USRP auto-bind (ADR 0013). Empty node/peer = no lab UDP. host:port strings.
    arc_allstar_lab_usrp_listen: str = ""
    arc_allstar_lab_usrp_node: str = ""
    arc_allstar_lab_arc_peer: str = ""
    arc_dmr_lab_usrp_listen: str = ""
    arc_dmr_lab_usrp_node: str = ""
    arc_dmr_lab_arc_peer: str = ""
    arc_echolink_lab_usrp_listen: str = ""
    arc_echolink_lab_usrp_node: str = ""
    arc_echolink_lab_arc_peer: str = ""
    # Local deny-list (ADR 0011 §9). Checked on session setup / while up.
    arc_deny_site_ids: list[int] = field(default_factory=list)
    arc_deny_pubkey_hashes: list[str] = field(default_factory=list)
    # Path health (ADR 0011 §13). Loss ratio 0–1; jitter in ms.
    arc_degraded_loss_ratio: float = 0.2
    arc_degraded_jitter_ms: float = 100.0
    # Abuse bounds (ADR 0011 §23).
    arc_handshake_rate_limit: int = 10  # per 60s per peer
    arc_media_rate_limit: int = 75  # per 1s per peer (~20 ms frames + headroom)
    # Remote DTMF → local macros (ADR 0011 §20). Off by default.
    arc_accept_dtmf_from_link: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "arc_peers", coerce_arc_peers(self.arc_peers))
        object.__setattr__(self, "arc_deny_site_ids", coerce_deny_site_ids(self.arc_deny_site_ids))
        object.__setattr__(
            self, "arc_deny_pubkey_hashes", coerce_deny_pubkey_hashes(self.arc_deny_pubkey_hashes)
        )


CLEAR_FIELDS = ("arc_site_static_key",)
