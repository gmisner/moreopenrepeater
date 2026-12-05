"""Arc RX → LinkAudio mix (ADR 0011)."""
from __future__ import annotations

import numpy as np
import pytest

from audio_io.patch import LinkAudio
from contracts.arc import ArcCodec, ArcMediaPacket

from api.arc_opus import load_opus
from api.arc_peer import ArcPeerSession, soft_limit
from api.service import LINK_ARC_NODE
from controller.events import RemoteKeyed


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def handle_link_event(self, event) -> None:
        self.events.append(event)


class _StubOpus:
    def __init__(self, pcm: bytes) -> None:
        self._pcm = pcm
        self.closed = False

    def decode(self, payload: bytes) -> bytes:
        assert payload
        return self._pcm

    def close(self) -> None:
        self.closed = True


def _lpcm_frame(amplitude: float = 0.25, samples: int = 160) -> bytes:
    data = (np.clip(np.full(samples, amplitude), -1.0, 1.0) * 32767).astype("<i2")
    return data.tobytes()


def _media(
    payload: bytes,
    *,
    codec: ArcCodec = ArcCodec.LPCM16_8K,
    keyup: bool = True,
    encrypted: bool = False,
) -> bytes:
    return ArcMediaPacket(
        seq=1,
        session_id=1,
        from_site_id=2,
        talkgroup_id=0,
        codec=codec,
        frame_ms=20,
        timestamp=0,
        payload=payload,
        keyup=keyup,
        encrypted=encrypted,
    ).pack()


def _drain_mixed(peer: ArcPeerSession, link: LinkAudio, datagram: bytes) -> np.ndarray:
    for _ in range(5):
        peer.handle_datagram(datagram, ("127.0.0.1", 44100))
    return link.exchange(np.zeros(320, dtype=np.float32), carrier=True)


def test_soft_limit_respects_ceiling():
    hot = np.array([2.0, -2.0], dtype=np.float32)
    out = soft_limit(hot, gain_db=0.0, ceiling=0.95)
    assert float(np.max(np.abs(out))) <= 0.95 + 1e-5


def test_clear_lpcm_keyup_pushes_link_audio():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None)
    peer.mark_session_ready(True)

    assert peer.handle_datagram(_media(_lpcm_frame()), ("127.0.0.1", 44100)) is not None
    assert peer.keyed is True
    assert any(isinstance(e, RemoteKeyed) and e.node_id == LINK_ARC_NODE and e.keyed for e in sink.events)
    mixed = _drain_mixed(peer, link, _media(_lpcm_frame()))
    assert float(np.max(np.abs(mixed))) > 0.01


def test_encrypted_without_cipher_skips_audio_but_keys():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None)
    peer.mark_session_ready(True)
    peer.handle_datagram(_media(_lpcm_frame(), encrypted=True), ("127.0.0.1", 44100))
    assert peer.keyed is True
    mixed = link.exchange(np.zeros(320, dtype=np.float32), carrier=True)
    assert float(np.max(np.abs(mixed))) < 1e-6


def test_opus_nb_without_decoder_keys_but_skips_audio():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None)
    peer.mark_session_ready(True)
    peer.handle_datagram(
        _media(b"\x01\x02\x03\x04", codec=ArcCodec.OPUS_NB),
        ("127.0.0.1", 44100),
    )
    assert peer.keyed is True
    assert peer.status()["opus_nb"] is False
    mixed = link.exchange(np.zeros(320, dtype=np.float32), carrier=True)
    assert float(np.max(np.abs(mixed))) < 1e-6


def test_opus_nb_stub_decoder_pushes_link_audio():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=_StubOpus(_lpcm_frame(0.3)))
    peer.mark_session_ready(True)
    mixed = _drain_mixed(peer, link, _media(b"fake-opus", codec=ArcCodec.OPUS_NB))
    assert peer.status()["opus_nb"] is True
    assert float(np.max(np.abs(mixed))) > 0.01


def test_opus_nb_libopus_roundtrip_when_available():
    opus = load_opus()
    if opus is None:
        pytest.skip("libopus not installed")
    try:
        encoded = opus.encode(_lpcm_frame(0.2))
        sink = _Sink()
        peer = ArcPeerSession(sink)
        peer.configure_peer("127.0.0.1", 44100)
        link = LinkAudio(16000)
        peer.attach_audio(link, 16000, opus=opus)
        peer.mark_session_ready(True)
        mixed = _drain_mixed(peer, link, _media(encoded, codec=ArcCodec.OPUS_NB))
        assert float(np.max(np.abs(mixed))) > 0.01
    finally:
        opus.close()
