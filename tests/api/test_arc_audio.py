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
        self.encoded: list[bytes] = []

    def decode(self, payload: bytes) -> bytes:
        assert payload
        return self._pcm

    def encode(self, pcm_le16: bytes) -> bytes:
        self.encoded.append(pcm_le16)
        return b"opus:" + pcm_le16[:8]

    def close(self) -> None:
        self.closed = True


def _offer_radio(link: LinkAudio, *, blocks: int = 5, amplitude: float = 0.2) -> None:
    """Simulate the audio processor offering repeating voice into LinkAudio."""
    for _ in range(blocks):
        link.exchange(np.full(320, amplitude, dtype=np.float32), carrier=True)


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
    peer.attach_audio(link, 16000, opus=None, opus_wb=None)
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
    peer.attach_audio(link, 16000, opus=None, opus_wb=None)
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
    peer.attach_audio(link, 16000, opus=None, opus_wb=None)
    peer.mark_session_ready(True)
    peer.handle_datagram(
        _media(b"\x01\x02\x03\x04", codec=ArcCodec.OPUS_NB),
        ("127.0.0.1", 44100),
    )
    assert peer.keyed is True
    assert peer.status()["opus_nb"] is False
    assert peer.status()["opus_wb"] is False
    mixed = link.exchange(np.zeros(320, dtype=np.float32), carrier=True)
    assert float(np.max(np.abs(mixed))) < 1e-6


def test_opus_nb_stub_decoder_pushes_link_audio():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=_StubOpus(_lpcm_frame(0.3)), opus_wb=None)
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
        peer.attach_audio(link, 16000, opus=opus, opus_wb=None)
        peer.mark_session_ready(True)
        mixed = _drain_mixed(peer, link, _media(encoded, codec=ArcCodec.OPUS_NB))
        assert float(np.max(np.abs(mixed))) > 0.01
    finally:
        opus.close()


def test_drain_outbound_lpcm_keyup_then_end():
    from contracts.arc import parse_media_packet

    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    peer.configure_identity(99)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None, opus_wb=None)
    peer.set_tx_codec("lpcm16_8k")
    peer.mark_session_ready(True)

    _offer_radio(link, blocks=6)
    frames = peer.drain_outbound()
    assert frames
    first = parse_media_packet(frames[0])
    assert first is not None
    assert first.keyup is True
    assert first.end is False
    assert first.from_site_id == 99
    assert first.codec is ArcCodec.LPCM16_8K
    assert peer.status()["tx_keyed"] is True

    end_frames = peer.drain_outbound()
    assert len(end_frames) == 1
    end = parse_media_packet(end_frames[0])
    assert end is not None
    assert end.end is True
    assert end.keyup is False
    assert peer.status()["tx_keyed"] is False


def test_drain_outbound_prefers_opus_encode():
    from contracts.arc import parse_media_packet

    stub = _StubOpus(_lpcm_frame(0.3))
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_identity(7)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=stub, opus_wb=None)
    peer.mark_session_ready(True)
    _offer_radio(link, blocks=6)
    frames = peer.drain_outbound()
    assert frames
    packet = parse_media_packet(frames[0])
    assert packet is not None
    assert packet.codec is ArcCodec.OPUS_NB
    assert stub.encoded


def test_opus_wb_stub_decoder_pushes_link_audio():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None, opus_wb=_StubOpus(_lpcm_frame(0.3, samples=320)))
    peer.mark_session_ready(True)
    mixed = _drain_mixed(peer, link, _media(b"fake-wb", codec=ArcCodec.OPUS_WB))
    assert peer.status()["opus_wb"] is True
    assert float(np.max(np.abs(mixed))) > 0.01


def test_drain_outbound_opus_wb_when_preferred():
    from contracts.arc import parse_media_packet

    stub = _StubOpus(_lpcm_frame(0.3, samples=320))

    def encode_wb(pcm_le16: bytes) -> bytes:
        assert len(pcm_le16) == 640
        stub.encoded.append(pcm_le16)
        return b"wb:" + pcm_le16[:8]

    stub.encode = encode_wb  # type: ignore[method-assign]
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_identity(7)
    link = LinkAudio(16000)
    peer.attach_audio(link, 16000, opus=None, opus_wb=stub)
    peer.set_tx_codec("opus_wb")
    peer.mark_session_ready(True)
    _offer_radio(link, blocks=8)
    frames = peer.drain_outbound()
    assert frames
    packet = parse_media_packet(frames[0])
    assert packet is not None
    assert packet.codec is ArcCodec.OPUS_WB
    assert stub.encoded


def test_opus_wb_libopus_roundtrip_when_available():
    opus = load_opus(16000)
    if opus is None:
        pytest.skip("libopus not installed")
    try:
        encoded = opus.encode(_lpcm_frame(0.2, samples=320))
        sink = _Sink()
        peer = ArcPeerSession(sink)
        peer.configure_peer("127.0.0.1", 44100)
        link = LinkAudio(16000)
        peer.attach_audio(link, 16000, opus=None, opus_wb=opus)
        peer.mark_session_ready(True)
        mixed = _drain_mixed(peer, link, _media(encoded, codec=ArcCodec.OPUS_WB))
        assert float(np.max(np.abs(mixed))) > 0.01
    finally:
        opus.close()
