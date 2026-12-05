"""Arc pinned-peer session → link_event + LinkAudio mix (ADR 0011 / #393).

Never owns GPIO/PTT. On media KEYUP/END emits `RemoteKeyed` for
`LINK_ARC_NODE`. Decrypted LPCM or Opus NB (8 kHz) is resampled,
soft-limited, and pushed into `LinkAudio` for the core mixer via `set_arc`.
Outbound: radio blocks from `LinkAudio.take_radio` are encoded (Opus NB
when available, else LPCM) and packed as ARC1 for the transport to send.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional, Protocol

import numpy as np

from audio_io.patch import LinkAudio
from audio_io.resample import StreamResampler
from controller.events import LinkStateChanged, RemoteKeyed
from contracts.arc import ArcCodec, ArcMediaPacket, parse_media_packet

from .arc_opus import FRAME_SAMPLES_8K_20MS, load_opus
from .service import LINK_ARC_NODE

_logger = logging.getLogger("moreopenrepeater.arc")

UNKEY_TIMEOUT_SECONDS = 0.5
ARC_WIRE_RATE = 8000
FRAME_MS = 20
MEDIA_AD = b"arc.media"
_AUTO_OPUS = object()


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
        self._from_peer: Optional[StreamResampler] = None
        self._to_peer: Optional[StreamResampler] = None
        self._recv_cipher: Any = None
        self._send_cipher: Any = None
        self._opus: Optional[_OpusCodec] = None
        self._owns_opus = False
        self._tx_pending = np.zeros(0, dtype=np.float32)
        self._tx_keyed = False
        self._tx_seq = 0
        self._tx_timestamp = 0
        self.rx_gain_db = 0.0
        self.rx_ceiling = 0.95

    def configure_peer(self, host: str, port: int) -> None:
        self.peer_host = (host or "").strip()
        self.peer_port = int(port or 0) & 0xFFFF

    def configure_identity(self, site_id: int, *, session_id: int = 1, talkgroup_id: int = 0) -> None:
        self.from_site_id = int(site_id) & 0xFFFFFFFF
        self.session_id = int(session_id) & 0xFFFFFFFF
        self.talkgroup_id = int(talkgroup_id) & 0xFFFFFFFF

    def peer_configured(self) -> bool:
        return bool(self.peer_host) and self.peer_port > 0

    def attach_audio(
        self,
        link: Optional[LinkAudio],
        sample_rate: int,
        *,
        opus: Any = _AUTO_OPUS,
    ) -> None:
        """Attach / detach the Arc audio bus (sample_rate is the mixer rate).

        `opus` defaults to auto-loading libopus; pass an object with
        `encode`/`decode`/`close` for tests, or None to force LPCM.
        """
        self._close_opus()
        self._link = link
        self._from_peer = StreamResampler(ARC_WIRE_RATE, sample_rate) if link is not None else None
        self._to_peer = StreamResampler(sample_rate, ARC_WIRE_RATE) if link is not None else None
        self._tx_pending = np.zeros(0, dtype=np.float32)
        self._tx_keyed = False
        if link is None:
            return
        if opus is _AUTO_OPUS:
            loaded = load_opus()
            self._opus = loaded
            self._owns_opus = loaded is not None
        else:
            self._opus = opus
            self._owns_opus = False

    def set_recv_cipher(self, cipher: Any) -> None:
        """Noise transport decryptor for ENCRYPTED media (spike-grade)."""
        self._recv_cipher = cipher

    def set_send_cipher(self, cipher: Any) -> None:
        """Noise transport encryptor for outbound ENCRYPTED media."""
        self._send_cipher = cipher

    def mark_session_ready(self, ready: bool = True) -> None:
        self.session_ready = ready
        if ready:
            self.set_linked(True)
        else:
            self.set_keyed(False)
            self.set_linked(False)
            self._recv_cipher = None
            self._send_cipher = None
            self._tx_keyed = False
            self._tx_pending = np.zeros(0, dtype=np.float32)

    def set_linked(self, linked: bool) -> None:
        if linked == self.linked:
            return
        if not linked and self.keyed:
            self.set_keyed(False)
        self.linked = linked
        self._service.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=linked))
        _logger.info("arc link %s", "up" if linked else "down")

    def set_keyed(self, keyed: bool) -> None:
        if keyed == self.keyed:
            return
        if keyed and not self.linked:
            self.set_linked(True)
        self.keyed = keyed
        self._service.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=keyed))
        _logger.info("arc %s", "keyed" if keyed else "unkeyed")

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
        packet = parse_media_packet(data)
        if packet is None:
            return None
        self._last_media_at = time.monotonic()
        if packet.keyup:
            self.set_keyed(True)
        if packet.end or not packet.keyup:
            self.set_keyed(False)
        self._push_audio(packet)
        return packet

    def _payload_pcm(self, packet: ArcMediaPacket, payload: bytes) -> Optional[bytes]:
        if packet.codec is ArcCodec.LPCM16_8K:
            return payload
        if packet.codec is ArcCodec.OPUS_NB:
            if self._opus is None:
                return None
            try:
                return self._opus.decode(payload)
            except Exception:
                _logger.debug("arc opus decode failed", exc_info=True)
                return None
        return None

    def _push_audio(self, packet: ArcMediaPacket) -> None:
        if self._link is None or self._from_peer is None:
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
        pcm = self._payload_pcm(packet, payload)
        if pcm is None:
            return
        samples = soft_limit(_from_pcm(pcm), gain_db=self.rx_gain_db, ceiling=self.rx_ceiling)
        self._link.add_phone(self._from_peer.process(samples))

    def drain_outbound(self) -> list[bytes]:
        """Pack ARC1 media from radio→peer audio for the UDP sender loop."""
        if not self.session_ready or self._link is None or self._to_peer is None:
            return []
        while (block := self._link.take_radio()) is not None:
            self._tx_pending = np.concatenate([self._tx_pending, self._to_peer.process(block)])
        out: list[bytes] = []
        while len(self._tx_pending) >= FRAME_SAMPLES_8K_20MS:
            frame = self._tx_pending[:FRAME_SAMPLES_8K_20MS]
            self._tx_pending = self._tx_pending[FRAME_SAMPLES_8K_20MS:]
            out.append(self._pack_outbound(frame, keyup=True, end=False))
            self._tx_keyed = True
        if not out and self._tx_keyed:
            out.append(self._pack_outbound(None, keyup=False, end=True))
            self._tx_keyed = False
        return out

    def _encode_payload(self, samples: np.ndarray) -> tuple[bytes, ArcCodec]:
        pcm = _to_pcm(samples)
        encode = getattr(self._opus, "encode", None) if self._opus is not None else None
        if encode is None:
            return pcm, ArcCodec.LPCM16_8K
        try:
            return encode(pcm), ArcCodec.OPUS_NB
        except Exception:
            _logger.debug("arc opus encode failed; falling back to LPCM", exc_info=True)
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
            self._tx_timestamp = (self._tx_timestamp + FRAME_SAMPLES_8K_20MS) & 0xFFFFFFFF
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
            "peer_host": self.peer_host,
            "peer_port": self.peer_port,
            "from_site_id": self.from_site_id,
            "audio_attached": self._link is not None,
            "opus_nb": self._opus is not None,
            "tx_keyed": self._tx_keyed,
        }

    def _close_opus(self) -> None:
        if self._owns_opus and self._opus is not None:
            try:
                self._opus.close()
            except Exception:
                _logger.debug("arc opus close failed", exc_info=True)
        self._opus = None
        self._owns_opus = False

    def reset(self) -> None:
        was_ready = self.session_ready or self.linked or self.keyed
        if was_ready:
            self.set_keyed(False)
            self.set_linked(False)
        self.session_ready = False
        self._last_media_at = 0.0
        self._recv_cipher = None
        self._send_cipher = None
        self._tx_keyed = False
        self._tx_pending = np.zeros(0, dtype=np.float32)
