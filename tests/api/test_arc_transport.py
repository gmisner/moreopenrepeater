"""Arc UDP + spike Noise handshake → link_event (#393)."""
from __future__ import annotations

import asyncio

import pytest

cryptography = pytest.importorskip("cryptography")

from contracts.arc import ArcCodec, ArcMediaPacket

from api.arc_peer import ArcPeerSession
from api.arc_transport import ArcUdpTransport
from api.service import LINK_ARC_NODE
from controller.events import RemoteKeyed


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


def test_two_peers_handshake_then_keyup():
    async def scenario():
        sink_a, sink_b = _Sink(), _Sink()
        peer_a, peer_b = ArcPeerSession(sink_a), ArcPeerSession(sink_b)
        port_a, port_b = 46111, 46112
        a = ArcUdpTransport(
            peer_a,
            listen_port=port_a,
            peer_host="127.0.0.1",
            peer_port=port_b,
            initiator=True,
        )
        b = ArcUdpTransport(
            peer_b,
            listen_port=port_b,
            peer_host="127.0.0.1",
            peer_port=port_a,
            initiator=False,
        )
        await b.start()
        await a.start()
        try:
            for _ in range(50):
                if a._handshake_complete and b._handshake_complete:
                    break
                await asyncio.sleep(0.05)
            assert a._handshake_complete and b._handshake_complete
            assert peer_a.session_ready and peer_b.session_ready

            assert a._transport is not None
            a._transport.sendto(_media(keyup=True), ("127.0.0.1", port_b))
            for _ in range(40):
                if peer_b.keyed:
                    break
                await asyncio.sleep(0.05)
            assert peer_b.keyed is True
            assert any(
                isinstance(e, RemoteKeyed) and e.node_id == LINK_ARC_NODE and e.keyed for e in sink_b.events
            )

            a._transport.sendto(_media(keyup=False, end=True, seq=2), ("127.0.0.1", port_b))
            for _ in range(40):
                if not peer_b.keyed:
                    break
                await asyncio.sleep(0.05)
            assert peer_b.keyed is False
        finally:
            await a.stop()
            await b.stop()

    asyncio.run(scenario())
