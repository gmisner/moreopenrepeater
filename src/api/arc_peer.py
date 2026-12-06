"""Arc pinned-peer session → link_event + LinkAudio mix (ADR 0011 / #393).

Never owns GPIO/PTT. On media KEYUP/END emits `RemoteKeyed` for
`LINK_ARC_NODE`. Decrypted LPCM, Opus NB (8 kHz), or Opus WB (16 kHz) is
resampled, soft-limited, and pushed into `LinkAudio` via `set_arc`.
Outbound prefers `tx_codec` (opus_nb default; opus_wb / lpcm optional).
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any, Mapping, Optional, Protocol

import numpy as np

from audio_io.patch import LinkAudio
from audio_io.resample import StreamResampler
from controller.events import LinkStateChanged, RemoteKeyed
from contracts import new_id, utc_now
from contracts.arc import (
    ARC_SCHEMA_VERSION,
    ArcCodec,
    ArcMediaPacket,
    MediaOffer,
    PresenceAnnounce,
    ServiceClass,
    SessionHello,
    SessionReject,
    TalkgroupJoin,
    decode_arc_signal_cbor,
    encode_arc_signal_cbor,
    parse_media_packet,
)
from contracts.arc_meshtastic import map_meshtastic_telemetry

from .arc_deny import is_denied
from .arc_observe import (
    ARC_DENY,
    ARC_DEGRADED,
    ARC_LINK_DOWN,
    ARC_LINK_KEYED,
    ARC_LINK_UNKEYED,
    ARC_LINK_UP,
    ARC_SESSION_DOWN,
    ARC_SESSION_REJECT,
    ARC_SESSION_UP,
    emit_arc,
)
from .arc_opus import FRAME_SAMPLES_8K_20MS, FRAME_SAMPLES_16K_20MS, load_opus
from .arc_rate_limit import SlidingWindowLimiter
from .service import LINK_ARC_NODE

_logger = logging.getLogger("moreopenrepeater.arc")

UNKEY_TIMEOUT_SECONDS = 0.5
ARC_WIRE_RATE_NB = 8000
ARC_WIRE_RATE_WB = 16000
FRAME_MS = 20
MEDIA_AD = b"arc.media"
SIGNAL_AD = b"arc.signal"
TELEMETRY_EMIT_SECONDS = 60.0
_SIGNAL_QUEUE_MAX = 8
_AUTO_OPUS = object()
TX_CODECS = frozenset({"opus_nb", "opus_wb", "lpcm16_8k"})
_LOSS_WINDOW = 50
VERSION_UNSUPPORTED = "version.unsupported"


class _LinkEventSink(Protocol):
    def handle_link_event(self, event: object) -> None: ...


class _OpusCodec(Protocol):
    def decode(self, payload: bytes) -> bytes: ...

    def encode(self, pcm_le16: bytes) -> bytes: ...

    def close(self) -> None: ...


def soft_limit(samples: np.ndarray, *, gain_db: float = 0.0, ceiling: float = 0.95) -> np.ndarray:
    """ADR 0011 soft limiter: gain then tanh soft ceiling before the mixer."""
    scaled = samples.astype(np.float32, copy=False) * (10.0 ** (gain_db / 20.0))
    if ceiling <= 0:
        return np.clip(scaled, -1.0, 1.0).astype(np.float32)
    return (ceiling * np.tanh(scaled / ceiling)).astype(np.float32)


def _from_pcm(payload: bytes) -> np.ndarray:
    return np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0


def _to_pcm(samples: np.ndarray) -> bytes:
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class ArcPeerSession:
    """One pinned peer's link + key state into the core, plus RX/TX audio."""

    def __init__(self, service: _LinkEventSink) -> None:
        self._service = service
        self.linked = False
        self.keyed = False
        self.session_ready = False
        self.peer_host = ""
        self.peer_port = 0
        self.from_site_id = 0
        self.session_id = 1
        self.talkgroup_id = 0
        self._last_media_at = 0.0
        self._link: Optional[LinkAudio] = None
        self._from_peer_8k: Optional[StreamResampler] = None
        self._from_peer_16k: Optional[StreamResampler] = None
        self._to_peer: Optional[StreamResampler] = None
        self._recv_cipher: Any = None
        self._send_cipher: Any = None
        self._opus_nb: Optional[_OpusCodec] = None
        self._opus_wb: Optional[_OpusCodec] = None
        self._owns_opus_nb = False
        self._owns_opus_wb = False
        self._tx_pending = np.zeros(0, dtype=np.float32)
        self._tx_keyed = False
        self._tx_seq = 0
        self._tx_timestamp = 0
        self._tx_frame_samples = FRAME_SAMPLES_8K_20MS
        self._mixer_rate = 16000
        self.tx_codec = "opus_nb"
        self.rx_gain_db = 0.0
        self.rx_ceiling = 0.95
        self._out_signals: deque[bytes] = deque(maxlen=_SIGNAL_QUEUE_MAX)
        self._telemetry_seq = 0
        self._last_telemetry_emit_at = 0.0
        self._last_remote_telemetry: Optional[dict[str, Any]] = None
        self._last_remote_presence: Optional[dict[str, Any]] = None
        self._telemetry_emitted = 0
        self._telemetry_dropped = 0
        self._presence_enabled = True
        self._noise_pattern = "xx"
        self._local_fingerprint: Optional[str] = None
        self._peer_pin_fingerprint: Optional[str] = None
        self._handshake_hash_hex: Optional[str] = None
        self._joined_talkgroup_id = 0
        self._accept_dtmf_from_link = False
        self._arc_version = ARC_SCHEMA_VERSION
        self._version_rejected = False
        self._deny_reason: Optional[str] = None
        self._last_rx_seq: Optional[int] = None
        self._media_seen = 0
        self._media_gaps = 0
        self._jitter_ms = 0.0
        self._degraded_loss_ratio = 0.2
        self._degraded_jitter_ms = 100.0
        self._media_limiter = SlidingWindowLimiter(limit=75, window_seconds=1.0)
        self._disconnect_requested = False
        self.peer_site_id = 0
        self._deny_site_ids: list[int] = []
        self._deny_pubkey_hashes: list[str] = []
        self._correlation_id: Optional[str] = None
        self._degraded_emitted = False
        self._deny_emitted = False

    def configure_peer(self, host: str, port: int) -> None:
        self.peer_host = (host or "").strip()
        self.peer_port = int(port or 0) & 0xFFFF

    def configure_identity(self, site_id: int, *, session_id: int = 1, talkgroup_id: int = 0) -> None:
        self.from_site_id = int(site_id) & 0xFFFFFFFF
        self.session_id = int(session_id) & 0xFFFFFFFF
        self.talkgroup_id = int(talkgroup_id) & 0xFFFFFFFF

    def configure_presence(self, enabled: bool) -> None:
        self._presence_enabled = bool(enabled)

    def configure_policy(
        self,
        *,
        accept_dtmf_from_link: bool = False,
        degraded_loss_ratio: float = 0.2,
        degraded_jitter_ms: float = 100.0,
        media_rate_limit: int = 75,
        peer_site_id: int = 0,
        arc_version: int = ARC_SCHEMA_VERSION,
        deny_site_ids: Optional[list[int]] = None,
        deny_pubkey_hashes: Optional[list[str]] = None,
    ) -> None:
        self._accept_dtmf_from_link = bool(accept_dtmf_from_link)
        self._degraded_loss_ratio = max(0.0, min(1.0, float(degraded_loss_ratio)))
        self._degraded_jitter_ms = max(0.0, float(degraded_jitter_ms))
        self._media_limiter = SlidingWindowLimiter(limit=max(1, int(media_rate_limit)), window_seconds=1.0)
        self.peer_site_id = int(peer_site_id or 0) & 0xFFFFFFFF
        self._arc_version = int(arc_version or ARC_SCHEMA_VERSION) & 0xFF
        self._deny_site_ids = list(deny_site_ids or [])
        self._deny_pubkey_hashes = list(deny_pubkey_hashes or [])

    def check_deny(self) -> Optional[str]:
        """ADR 0011 §9: refuse session when site_id / pubkey fingerprint is listed."""
        reason = is_denied(
            site_id=self.peer_site_id,
            fingerprint=self._peer_pin_fingerprint,
            deny_site_ids=self._deny_site_ids,
            deny_pubkey_hashes=self._deny_pubkey_hashes,
        )
        if reason:
            self._deny_reason = reason
            if not self._deny_emitted:
                self._deny_emitted = True
                emit_arc(
                    ARC_DENY,
                    "arc peer denied",
                    correlation_id=self._correlation_id,
                    reason=reason,
                    **self._observe_ctx(),
                )
        return reason

    def _observe_ctx(self) -> dict[str, Any]:
        return {
            "peer_host": self.peer_host or None,
            "peer_port": self.peer_port or None,
            "from_site_id": self.from_site_id or None,
            "peer_site_id": self.peer_site_id or None,
            "local_fingerprint": self._local_fingerprint,
            "peer_pin_fingerprint": self._peer_pin_fingerprint,
            "noise_pattern": self._noise_pattern,
            "talkgroup_id": self.talkgroup_id or None,
        }

    def _emit_degraded_if_needed(self) -> None:
        if self._degraded_emitted or not self.degraded:
            return
        self._degraded_emitted = True
        loss = self._media_gaps / max(1, self._media_seen) if self._media_seen else 0.0
        emit_arc(
            ARC_DEGRADED,
            "arc link degraded",
            correlation_id=self._correlation_id,
            loss_ratio=round(loss, 3),
            jitter_ms=round(self._jitter_ms, 1),
            **self._observe_ctx(),
        )

    def allows_dtmf_from_link(self) -> bool:
        """ADR 0011 §20: remote DTMF must not key local macros unless opted in."""
        return bool(self._accept_dtmf_from_link)

    def inject_remote_dtmf(self, digit: str) -> bool:
        """Future path for decoded link DTMF. Default-off; never reaches macros."""
        if not self.allows_dtmf_from_link():
            return False
        _ = digit
        return False

    @property
    def degraded(self) -> bool:
        if not self.session_ready:
            return False
        if self._media_seen >= 10:
            loss = self._media_gaps / max(1, self._media_seen)
            if loss >= self._degraded_loss_ratio > 0:
                return True
        return self._jitter_ms >= self._degraded_jitter_ms > 0

    @property
    def disconnect_requested(self) -> bool:
        return self._disconnect_requested

    def clear_disconnect_request(self) -> None:
        self._disconnect_requested = False

    def set_noise_identity(
        self,
        *,
        pattern: str,
        local_fingerprint: str | None,
        peer_pin_fingerprint: str | None,
        handshake_hash_hex: str | None,
    ) -> None:
        self._noise_pattern = pattern if pattern in ("xx", "ik") else "xx"
        self._local_fingerprint = local_fingerprint
        self._peer_pin_fingerprint = peer_pin_fingerprint
        self._handshake_hash_hex = handshake_hash_hex

    def peer_configured(self) -> bool:
        return bool(self.peer_host) and self.peer_port > 0

    def set_tx_codec(self, codec: str) -> None:
        name = (codec or "opus_nb").strip().lower()
        self.tx_codec = name if name in TX_CODECS else "opus_nb"
        self._rebind_tx_path()

    def attach_audio(
        self,
        link: Optional[LinkAudio],
        sample_rate: int,
        *,
        opus: Any = _AUTO_OPUS,
        opus_wb: Any = _AUTO_OPUS,
    ) -> None:
        """Attach / detach the Arc audio bus (sample_rate is the mixer rate).

        `opus` / `opus_wb` default to auto-loading libopus; pass codec objects
        for tests, or None to disable that rate.
        """
        self._close_opus()
        self._link = link
        self._mixer_rate = int(sample_rate)
        self._from_peer_8k = StreamResampler(ARC_WIRE_RATE_NB, sample_rate) if link is not None else None
        self._from_peer_16k = StreamResampler(ARC_WIRE_RATE_WB, sample_rate) if link is not None else None
        self._tx_pending = np.zeros(0, dtype=np.float32)
        self._tx_keyed = False
        if link is None:
            self._to_peer = None
            return
        if opus is _AUTO_OPUS:
            loaded = load_opus(ARC_WIRE_RATE_NB)
            self._opus_nb = loaded
            self._owns_opus_nb = loaded is not None
        else:
            self._opus_nb = opus
            self._owns_opus_nb = False
        if opus_wb is _AUTO_OPUS:
            loaded_wb = load_opus(ARC_WIRE_RATE_WB)
            self._opus_wb = loaded_wb
            self._owns_opus_wb = loaded_wb is not None
        else:
            self._opus_wb = opus_wb
            self._owns_opus_wb = False
        self._rebind_tx_path()

    def _rebind_tx_path(self) -> None:
        if self._link is None:
            self._to_peer = None
            return
        rate = getattr(self, "_mixer_rate", 16000)
        if self.tx_codec == "opus_wb" and self._opus_wb is not None:
            self._to_peer = StreamResampler(rate, ARC_WIRE_RATE_WB)
            self._tx_frame_samples = FRAME_SAMPLES_16K_20MS
        else:
            self._to_peer = StreamResampler(rate, ARC_WIRE_RATE_NB)
            self._tx_frame_samples = FRAME_SAMPLES_8K_20MS
        self._tx_pending = np.zeros(0, dtype=np.float32)

    def set_recv_cipher(self, cipher: Any) -> None:
        """Noise transport decryptor for ENCRYPTED media (spike-grade)."""
        self._recv_cipher = cipher

    def set_send_cipher(self, cipher: Any) -> None:
        """Noise transport encryptor for outbound ENCRYPTED media."""
        self._send_cipher = cipher

    def mark_session_ready(self, ready: bool = True) -> None:
        was_ready = self.session_ready
        self.session_ready = ready
        if ready:
            if not self._correlation_id:
                self._correlation_id = new_id()
            if not was_ready:
                emit_arc(
                    ARC_SESSION_UP,
                    "arc session up",
                    correlation_id=self._correlation_id,
                    **self._observe_ctx(),
                )
            self.set_linked(True)
            return
        self.set_keyed(False)
        self.set_linked(False)
        self._recv_cipher = None
        self._send_cipher = None
        self._tx_keyed = False
        self._tx_pending = np.zeros(0, dtype=np.float32)
        if was_ready and self._correlation_id:
            emit_arc(
                ARC_SESSION_DOWN,
                "arc session down",
                correlation_id=self._correlation_id,
                reason=self._deny_reason,
                **self._observe_ctx(),
            )
            self._correlation_id = None
            self._degraded_emitted = False

    def set_linked(self, linked: bool) -> None:
        if linked == self.linked:
            return
        if not linked and self.keyed:
            self.set_keyed(False)
        self.linked = linked
        self._service.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=linked))
        emit_arc(
            ARC_LINK_UP if linked else ARC_LINK_DOWN,
            "arc link up" if linked else "arc link down",
            correlation_id=self._correlation_id,
            **self._observe_ctx(),
        )

    def set_keyed(self, keyed: bool) -> None:
        if keyed == self.keyed:
            return
        if keyed and not self.linked:
            self.set_linked(True)
        self.keyed = keyed
        self._service.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=keyed))
        emit_arc(
            ARC_LINK_KEYED if keyed else ARC_LINK_UNKEYED,
            "arc link keyed" if keyed else "arc link unkeyed",
            correlation_id=self._correlation_id,
            **self._observe_ctx(),
        )

    def accept_source(self, host: str, port: int) -> bool:
        if not self.peer_configured():
            return False
        if host != self.peer_host:
            return False
        return port == self.peer_port

    def handle_datagram(self, data: bytes, source: tuple[str, int]) -> Optional[ArcMediaPacket]:
        """Parse ARC1 media; drive key flags; push decoded audio into LinkAudio."""
        if not self.session_ready:
            return None
        host, port = source
        if not self.accept_source(host, port):
            return None
        if not self._media_limiter.allow():
            if self._media_limiter.violations >= 5:
                self._request_disconnect("rate.media")
            return None
        packet = parse_media_packet(data)
        if packet is None:
            return None
        now = time.monotonic()
        if self._last_media_at:
            gap_ms = (now - self._last_media_at) * 1000.0
            # Expected ~20 ms; excess beyond frame is treated as jitter sample.
            self._jitter_ms = max(0.0, gap_ms - float(FRAME_MS))
        self._last_media_at = now
        self._note_media_seq(packet.seq)
        self._emit_degraded_if_needed()
        if packet.keyup:
            self.set_keyed(True)
        if packet.end or not packet.keyup:
            self.set_keyed(False)
        self._push_audio(packet)
        return packet

    def _note_media_seq(self, seq: int) -> None:
        self._media_seen = min(_LOSS_WINDOW, self._media_seen + 1)
        if self._last_rx_seq is not None:
            expected = (self._last_rx_seq + 1) & 0xFFFFFFFF
            if seq != expected:
                self._media_gaps = min(_LOSS_WINDOW, self._media_gaps + 1)
        self._last_rx_seq = int(seq) & 0xFFFFFFFF

    def _request_disconnect(self, reason: str) -> None:
        self._deny_reason = reason
        self._disconnect_requested = True
        if reason == VERSION_UNSUPPORTED or reason.startswith("session.") or reason.startswith("rate."):
            emit_arc(
                ARC_SESSION_REJECT,
                "arc session rejected",
                correlation_id=self._correlation_id,
                reason=reason,
                **self._observe_ctx(),
            )
        _logger.info("arc peer disconnect requested reason=%s", reason)

    def handle_signal_datagram(self, data: bytes, source: tuple[str, int]) -> bool:
        """Decrypt Noise-wrapped CBOR signaling (telemetry/control). Never affects PTT."""
        if not self.session_ready or self._recv_cipher is None:
            return False
        host, port = source
        if not self.accept_source(host, port):
            return False
        try:
            plain = self._recv_cipher.decrypt_with_ad(SIGNAL_AD, data)
            message = decode_arc_signal_cbor(plain)
        except Exception:
            _logger.debug("arc signal decrypt/parse failed", exc_info=True)
            return False
        method = getattr(message, "method", None)
        if method == "session.hello":
            return self._on_session_hello(message)
        if method == "session.reject":
            reason = str(getattr(message, "reason", "") or "") or "session.reject"
            self._version_rejected = reason == VERSION_UNSUPPORTED
            self._request_disconnect(reason)
            return True
        if method == "telemetry.report":
            self._last_remote_telemetry = {
                "method": method,
                "status_text": getattr(message, "status_text", "") or "",
                "latitude": getattr(message, "latitude", None),
                "longitude": getattr(message, "longitude", None),
                "readings": [
                    {"name": r.name, "value": r.value, "unit": r.unit}
                    for r in (getattr(message, "readings", None) or [])
                ],
                "from_site": getattr(message, "from_site", None),
                "at": time.time(),
            }
            return True
        if method == "presence.announce":
            self._last_remote_presence = {
                "method": method,
                "online": bool(getattr(message, "online", True)),
                "site_id": getattr(message, "site_id", 0),
                "endpoints": list(getattr(message, "endpoints", None) or []),
                "capabilities": list(getattr(message, "capabilities", None) or []),
                "voice_link_allowed": bool(getattr(message, "voice_link_allowed", False)),
                "from_site": getattr(message, "from_site", None),
                "at": time.time(),
            }
            return True
        if method == "tg.join":
            self._joined_talkgroup_id = int(getattr(message, "talkgroup_id", 0) or 0) & 0xFFFFFFFF
            return True
        if method == "tg.leave":
            left = int(getattr(message, "talkgroup_id", 0) or 0) & 0xFFFFFFFF
            if left and left == self._joined_talkgroup_id:
                self._joined_talkgroup_id = 0
            return True
        return False

    def _on_session_hello(self, message: Any) -> bool:
        remote_version = int(getattr(message, "arc_version", ARC_SCHEMA_VERSION) or ARC_SCHEMA_VERSION)
        remote_site = int(getattr(message, "site_id", 0) or 0) & 0xFFFFFFFF
        if remote_site > 0:
            self.peer_site_id = remote_site
        if remote_version != self._arc_version:
            self._version_rejected = True
            reject = SessionReject(
                schema_version=ARC_SCHEMA_VERSION,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=new_id(),
                seq=0,
                from_site=f"site_{self.from_site_id}" if self.from_site_id else "site_local",
                to_site="site_peer",
                service_class=ServiceClass.AMATEUR,
                reason=VERSION_UNSUPPORTED,
                request_id=str(getattr(message, "message_id", "") or new_id()),
            )
            self._queue_signal(reject)
            self._request_disconnect(VERSION_UNSUPPORTED)
            return True
        return True

    def _queue_signal(self, message: Any) -> bool:
        if not self.session_ready or self._send_cipher is None:
            return False
        if len(self._out_signals) >= _SIGNAL_QUEUE_MAX:
            return False
        try:
            ciphertext = self._send_cipher.encrypt_with_ad(SIGNAL_AD, encode_arc_signal_cbor(message))
        except Exception:
            _logger.debug("arc signal encrypt failed", exc_info=True)
            return False
        self._out_signals.append(ciphertext)
        return True

    def maybe_emit_session_hello(self) -> bool:
        """Advertise wire major + media offer after Noise completes (ADR 0011 §11)."""
        codecs: list[str] = []
        if self.tx_codec in ("opus_nb", "opus_wb", "lpcm16_8k"):
            codecs.append(self.tx_codec)
        for name in ("opus_nb", "opus_wb", "lpcm16_8k"):
            if name not in codecs:
                codecs.append(name)
        caps = ["arc.media", "arc.signal", f"noise.{self._noise_pattern}", f"arc_version.{self._arc_version}"]
        if self.talkgroup_id:
            caps.append(f"tg.{self.talkgroup_id}")
        hello = SessionHello(
            schema_version=ARC_SCHEMA_VERSION,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            from_site=f"site_{self.from_site_id}" if self.from_site_id else "site_local",
            to_site="site_peer",
            service_class=ServiceClass.AMATEUR,
            site_id=self.from_site_id,
            arc_version=self._arc_version,
            media_offer=MediaOffer(codecs=codecs[:8], frame_ms=FRAME_MS),  # type: ignore[arg-type]
            capabilities=caps,
        )
        return self._queue_signal(hello)

    def maybe_emit_presence(self, *, online: bool = True) -> bool:
        """Private presence.announce after session up (directory stays local)."""
        if not self._presence_enabled:
            return False
        endpoints: list[str] = []
        if self.peer_host and self.peer_port:
            endpoints.append(f"udp://{self.peer_host}:{self.peer_port}")
        caps = ["arc.media", "arc.signal", f"noise.{self._noise_pattern}"]
        if self.talkgroup_id:
            caps.append(f"tg.{self.talkgroup_id}")
        announce = PresenceAnnounce(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            from_site=f"site_{self.from_site_id}" if self.from_site_id else "site_local",
            to_site="site_peer",
            service_class=ServiceClass.AMATEUR,
            online=online,
            site_id=self.from_site_id,
            endpoints=endpoints,
            capabilities=caps,
            voice_link_allowed=True,
        )
        return self._queue_signal(announce)

    def maybe_emit_talkgroup_join(self) -> bool:
        """Advertise preferred talkgroup after session up when configured."""
        if self.talkgroup_id <= 0:
            return False
        join = TalkgroupJoin(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            from_site=f"site_{self.from_site_id}" if self.from_site_id else "site_local",
            to_site="site_peer",
            service_class=ServiceClass.AMATEUR,
            talkgroup_id=self.talkgroup_id,
            static=True,
        )
        if self._queue_signal(join):
            self._joined_talkgroup_id = self.talkgroup_id
            return True
        return False

    def maybe_emit_meshtastic(
        self,
        snapshot: Mapping[str, Any],
        *,
        peer_site_id: int = 0,
        interval_s: float = TELEMETRY_EMIT_SECONDS,
    ) -> bool:
        """Rate-limited Meshtastic snapshot → encrypted telemetry.report CBOR."""
        if not self.session_ready or self._send_cipher is None:
            return False
        now = time.monotonic()
        if self._last_telemetry_emit_at and (now - self._last_telemetry_emit_at) < interval_s:
            return False
        if len(self._out_signals) >= _SIGNAL_QUEUE_MAX:
            self._telemetry_dropped += 1
            return False
        from_site = f"site_{self.from_site_id}" if self.from_site_id else "site_local"
        to_site = f"site_{peer_site_id}" if peer_site_id else "site_peer"
        self._telemetry_seq = (self._telemetry_seq + 1) & 0xFFFFFFFF
        report = map_meshtastic_telemetry(
            device_metrics={
                "battery_level": snapshot.get("battery_level"),
                "voltage": snapshot.get("voltage"),
                "channel_utilization": snapshot.get("channel_utilization"),
                "air_util_tx": snapshot.get("air_util_tx"),
                "uptime_seconds": snapshot.get("uptime_seconds"),
            },
            latitude=snapshot.get("latitude") if isinstance(snapshot.get("latitude"), (int, float)) else None,
            longitude=snapshot.get("longitude") if isinstance(snapshot.get("longitude"), (int, float)) else None,
            status_text=str(snapshot.get("status_text") or ""),
            from_site=from_site,
            to_site=to_site,
            service_class=ServiceClass.AMATEUR,
            seq=self._telemetry_seq,
        )
        try:
            ciphertext = self._send_cipher.encrypt_with_ad(SIGNAL_AD, encode_arc_signal_cbor(report))
        except Exception:
            _logger.debug("arc telemetry encrypt failed", exc_info=True)
            return False
        self._out_signals.append(ciphertext)
        self._last_telemetry_emit_at = now
        self._telemetry_emitted += 1
        return True

    def drain_outbound_signals(self) -> list[bytes]:
        """Encrypted signaling datagrams (telemetry) for the UDP sender."""
        if not self.session_ready:
            return []
        out = list(self._out_signals)
        self._out_signals.clear()
        return out

    def _payload_pcm(self, packet: ArcMediaPacket, payload: bytes) -> Optional[tuple[bytes, int]]:
        """Return (pcm_le16, wire_rate) or None."""
        if packet.codec is ArcCodec.LPCM16_8K:
            return payload, ARC_WIRE_RATE_NB
        if packet.codec is ArcCodec.OPUS_NB:
            if self._opus_nb is None:
                return None
            try:
                return self._opus_nb.decode(payload), ARC_WIRE_RATE_NB
            except Exception:
                _logger.debug("arc opus nb decode failed", exc_info=True)
                return None
        if packet.codec is ArcCodec.OPUS_WB:
            if self._opus_wb is None:
                return None
            try:
                return self._opus_wb.decode(payload), ARC_WIRE_RATE_WB
            except Exception:
                _logger.debug("arc opus wb decode failed", exc_info=True)
                return None
        return None

    def _push_audio(self, packet: ArcMediaPacket) -> None:
        if self._link is None:
            return
        payload = packet.payload
        if packet.encrypted:
            if self._recv_cipher is None:
                return
            try:
                payload = self._recv_cipher.decrypt_with_ad(MEDIA_AD, payload)
            except Exception:
                _logger.debug("arc media decrypt failed", exc_info=True)
                return
        if not payload or packet.end:
            return
        decoded = self._payload_pcm(packet, payload)
        if decoded is None:
            return
        pcm, wire_rate = decoded
        resampler = self._from_peer_16k if wire_rate == ARC_WIRE_RATE_WB else self._from_peer_8k
        if resampler is None:
            return
        samples = soft_limit(_from_pcm(pcm), gain_db=self.rx_gain_db, ceiling=self.rx_ceiling)
        self._link.add_phone(resampler.process(samples))

    def offer_radio(self, block: np.ndarray) -> None:
        """Queue one mixer-rate radio block for TX (shared-bus fan-out)."""
        if not self.session_ready or self._to_peer is None:
            return
        samples = np.asarray(block, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            return
        self._tx_pending = np.concatenate([self._tx_pending, self._to_peer.process(samples)])

    def drain_outbound(self, *, take_from_link: bool = True) -> list[bytes]:
        """Pack ARC1 media from radio→peer audio for the UDP sender loop.

        When ``take_from_link`` is False, the caller already fed radio via
        ``offer_radio`` (N-peer fan-out on one LinkAudio bus).
        """
        if not self.session_ready or self._to_peer is None:
            return []
        if take_from_link:
            if self._link is None:
                return []
            while (block := self._link.take_radio()) is not None:
                self._tx_pending = np.concatenate([self._tx_pending, self._to_peer.process(block)])
        frame_n = self._tx_frame_samples
        out: list[bytes] = []
        while len(self._tx_pending) >= frame_n:
            frame = self._tx_pending[:frame_n]
            self._tx_pending = self._tx_pending[frame_n:]
            out.append(self._pack_outbound(frame, keyup=True, end=False))
            self._tx_keyed = True
        if not out and self._tx_keyed:
            out.append(self._pack_outbound(None, keyup=False, end=True))
            self._tx_keyed = False
        return out

    def _encode_payload(self, samples: np.ndarray) -> tuple[bytes, ArcCodec]:
        pcm = _to_pcm(samples)
        if self.tx_codec == "lpcm16_8k":
            return pcm, ArcCodec.LPCM16_8K
        if self.tx_codec == "opus_wb" and self._opus_wb is not None:
            encode = getattr(self._opus_wb, "encode", None)
            if encode is not None:
                try:
                    return encode(pcm), ArcCodec.OPUS_WB
                except Exception:
                    _logger.debug("arc opus wb encode failed; falling back to 8 kHz LPCM", exc_info=True)
            # 16 kHz frame → every-other sample for LPCM16_8K LAN stand-in.
            return _to_pcm(samples[::2]), ArcCodec.LPCM16_8K
        if self._opus_nb is not None:
            encode = getattr(self._opus_nb, "encode", None)
            if encode is not None:
                try:
                    return encode(pcm), ArcCodec.OPUS_NB
                except Exception:
                    _logger.debug("arc opus nb encode failed; falling back to LPCM", exc_info=True)
        return pcm, ArcCodec.LPCM16_8K

    def _pack_outbound(
        self,
        samples: Optional[np.ndarray],
        *,
        keyup: bool,
        end: bool,
    ) -> bytes:
        if samples is None:
            payload = b""
            codec = ArcCodec.LPCM16_8K
        else:
            payload, codec = self._encode_payload(samples)
        encrypted = False
        if self._send_cipher is not None and payload:
            try:
                payload = self._send_cipher.encrypt_with_ad(MEDIA_AD, payload)
                encrypted = True
            except Exception:
                _logger.debug("arc media encrypt failed", exc_info=True)
                payload = b""
                encrypted = False
        self._tx_seq = (self._tx_seq + 1) & 0xFFFFFFFF
        if samples is not None:
            self._tx_timestamp = (self._tx_timestamp + self._tx_frame_samples) & 0xFFFFFFFF
        return ArcMediaPacket(
            seq=self._tx_seq,
            session_id=self.session_id,
            from_site_id=self.from_site_id,
            talkgroup_id=self.talkgroup_id,
            codec=codec,
            frame_ms=FRAME_MS,
            timestamp=self._tx_timestamp,
            payload=payload,
            keyup=keyup,
            end=end,
            encrypted=encrypted,
        ).pack()

    def tick_unkey_watchdog(self, now: Optional[float] = None) -> None:
        if not self.keyed:
            return
        now = time.monotonic() if now is None else now
        if self._last_media_at and (now - self._last_media_at) >= UNKEY_TIMEOUT_SECONDS:
            self.set_keyed(False)

    def status(self) -> dict:
        return {
            "node_id": LINK_ARC_NODE,
            "linked": self.linked,
            "keyed": self.keyed,
            "session_ready": self.session_ready,
            "degraded": self.degraded,
            "peer_host": self.peer_host,
            "peer_port": self.peer_port,
            "from_site_id": self.from_site_id,
            "peer_site_id": self.peer_site_id,
            "audio_attached": self._link is not None,
            "opus_nb": self._opus_nb is not None,
            "opus_wb": self._opus_wb is not None,
            "tx_codec": self.tx_codec,
            "tx_keyed": self._tx_keyed,
            "talkgroup_id": self.talkgroup_id,
            "joined_talkgroup_id": self._joined_talkgroup_id,
            "noise_pattern": self._noise_pattern,
            "local_fingerprint": self._local_fingerprint,
            "peer_pin_fingerprint": self._peer_pin_fingerprint,
            "handshake_hash": self._handshake_hash_hex,
            "arc_version": self._arc_version,
            "version_rejected": self._version_rejected,
            "deny_reason": self._deny_reason,
            "accept_dtmf_from_link": self._accept_dtmf_from_link,
            "media_rate_violations": self._media_limiter.violations,
            "jitter_ms": round(self._jitter_ms, 1),
            "correlation_id": self._correlation_id,
            "telemetry_emitted": self._telemetry_emitted,
            "telemetry_dropped": self._telemetry_dropped,
            "last_remote_telemetry": self._last_remote_telemetry,
            "last_remote_presence": self._last_remote_presence,
        }

    def _close_opus(self) -> None:
        if self._owns_opus_nb and self._opus_nb is not None:
            try:
                self._opus_nb.close()
            except Exception:
                _logger.debug("arc opus nb close failed", exc_info=True)
        if self._owns_opus_wb and self._opus_wb is not None:
            try:
                self._opus_wb.close()
            except Exception:
                _logger.debug("arc opus wb close failed", exc_info=True)
        self._opus_nb = None
        self._opus_wb = None
        self._owns_opus_nb = False
        self._owns_opus_wb = False

    def reset(self) -> None:
        was_session = self.session_ready
        correlation_id = self._correlation_id
        was_live = was_session or self.linked or self.keyed
        if was_live:
            self.set_keyed(False)
            self.set_linked(False)
        self.session_ready = False
        self._last_media_at = 0.0
        self._recv_cipher = None
        self._send_cipher = None
        self._tx_keyed = False
        self._tx_pending = np.zeros(0, dtype=np.float32)
        self._out_signals.clear()
        self._last_remote_telemetry = None
        self._last_remote_presence = None
        self._joined_talkgroup_id = 0
        self._handshake_hash_hex = None
        self._last_rx_seq = None
        self._media_seen = 0
        self._media_gaps = 0
        self._jitter_ms = 0.0
        self._disconnect_requested = False
        self._media_limiter.reset()
        if was_session and correlation_id:
            emit_arc(
                ARC_SESSION_DOWN,
                "arc session down",
                correlation_id=correlation_id,
                reason=self._deny_reason,
                **self._observe_ctx(),
            )
        self._correlation_id = None
        self._degraded_emitted = False
        self._deny_emitted = False
