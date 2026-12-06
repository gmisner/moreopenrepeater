from __future__ import annotations

from dataclasses import dataclass
"""ArcConfig: optional Arc inter-repeater link module (ADR 0011)."""


@dataclass(frozen=True)
class ArcConfig:
    # Off by default — no peer sockets, no link_event, no RF path.
    arc_enabled: bool = False
    # Issued u32 site id (0 = unset). Operators / club CA assign; not random mint.
    arc_site_id: int = 0
    # Feature flag: allow running localhost spikes for self-check. Still no peer mesh.
    arc_spike_loopback: bool = False
    # Pinned peer (empty / port 0 = no session even when enabled).
    arc_peer_host: str = ""
    arc_peer_port: int = 0
    # Local UDP listen for Arc media/control (0 = unset / do not bind).
    arc_listen_port: int = 0
    # Noise XX role for the pinned peer (one side must be initiator).
    arc_noise_initiator: bool = True
    # Noise pattern: xx (default) or ik when peer static pubkey is pinned.
    arc_noise_pattern: str = "xx"
    # Optional persistent local X25519 static private key (64 hex chars). Empty = ephemeral.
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
