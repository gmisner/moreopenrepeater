"""Arc peer session → link_event only (ADR 0011)."""
from __future__ import annotations

import pytest

from controller.events import LinkStateChanged, RemoteKeyed
from contracts.arc import ArcCodec, ArcMediaPacket

from api.arc_module import ArcModule, ArcModuleError
from api.arc_peer import UNKEY_TIMEOUT_SECONDS, ArcPeerSession
from api.service import LINK_ARC_NODE
from controller.config import RepeaterConfig


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def handle_link_event(self, event) -> None:
        self.events.append(event)


def _media(*, keyup: bool, end: bool = False, seq: int = 1) -> bytes:
    return ArcMediaPacket(
        seq=seq,
        session_id=1,
        from_site_id=2,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=0,
        payload=b"\x00\x01",
        keyup=keyup,
        end=end,
    ).pack()


def test_link_arc_node_constant():
    assert LINK_ARC_NODE == "arc"


def test_media_keyup_emits_remote_keyed():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    peer.mark_session_ready(True)
    assert any(isinstance(e, LinkStateChanged) and e.linked for e in sink.events)
    sink.events.clear()

    assert peer.handle_datagram(_media(keyup=True), ("127.0.0.1", 44100)) is not None
    assert peer.keyed is True
    assert isinstance(sink.events[-1], RemoteKeyed)
    assert sink.events[-1].node_id == LINK_ARC_NODE
    assert sink.events[-1].keyed is True

    peer.handle_datagram(_media(keyup=False, end=True, seq=2), ("127.0.0.1", 44100))
    assert peer.keyed is False
    assert sink.events[-1].keyed is False


def test_ignores_media_until_session_ready_and_wrong_source():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    assert peer.handle_datagram(_media(keyup=True), ("127.0.0.1", 44100)) is None
    peer.mark_session_ready(True)
    sink.events.clear()
    assert peer.handle_datagram(_media(keyup=True), ("10.0.0.2", 44100)) is None
    assert peer.keyed is False
    assert peer.handle_datagram(_media(keyup=True), ("127.0.0.1", 9999)) is None


def test_unkey_watchdog():
    sink = _Sink()
    peer = ArcPeerSession(sink)
    peer.configure_peer("127.0.0.1", 44100)
    peer.mark_session_ready(True)
    peer.handle_datagram(_media(keyup=True), ("127.0.0.1", 44100))
    assert peer.keyed is True
    peer.tick_unkey_watchdog(now=peer._last_media_at + UNKEY_TIMEOUT_SECONDS + 0.01)
    assert peer.keyed is False


def test_module_ingest_requires_active_session():
    sink = _Sink()
    mod = ArcModule(
        lambda: RepeaterConfig(
            arc_enabled=True,
            arc_peer_host="127.0.0.1",
            arc_peer_port=44100,
        ),
        service=sink,
    )
    mod.start()
    assert mod.ingest_media_datagram(_media(keyup=True), ("127.0.0.1", 44100)) is False
    mod.mark_session_ready(True)
    assert mod.status()["link_state"] == "up"
    assert mod.ingest_media_datagram(_media(keyup=True), ("127.0.0.1", 44100)) is True
    assert mod.status()["link_state"] == "keyed"
    assert sink.events[-1].keyed is True


def test_module_mark_session_ready_needs_peer():
    sink = _Sink()
    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True), service=sink)
    mod.start()
    with pytest.raises(ArcModuleError, match="peer"):
        mod.mark_session_ready(True)


def test_gmrs_blocks_peer_session():
    sink = _Sink()
    mod = ArcModule(
        lambda: RepeaterConfig(arc_enabled=True, gmrs_mode=True, arc_peer_host="127.0.0.1", arc_peer_port=1),
        service=sink,
    )
    mod.start()
    assert mod.status()["blocked_reason"] == "gmrs_wireline_forbidden"
    assert mod.ingest_media_datagram(_media(keyup=True), ("127.0.0.1", 1)) is False


def test_audio_key_nodes_include_arc():
    from api.service.links import _AUDIO_KEY_NODES

    assert LINK_ARC_NODE in _AUDIO_KEY_NODES
