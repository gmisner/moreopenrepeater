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


def test_two_peers_handshake_via_outbound_relay():
    async def scenario():
        from api.arc_relay import ArcRelayServer

        relay = ArcRelayServer(listen_host="127.0.0.1", listen_port=0)
        await relay.start()
        relay_port = relay.listen_port

        sink_a, sink_b = _Sink(), _Sink()
        peer_a, peer_b = ArcPeerSession(sink_a), ArcPeerSession(sink_b)
        port_a, port_b = 46121, 46122
        a = ArcUdpTransport(
            peer_a,
            listen_port=port_a,
            peer_host="",
            peer_port=0,
            initiator=True,
            local_site_id=1,
            peer_site_id=2,
            outbound_relay_host="127.0.0.1",
            outbound_relay_port=relay_port,
        )
        b = ArcUdpTransport(
            peer_b,
            listen_port=port_b,
            peer_host="",
            peer_port=0,
            initiator=False,
            local_site_id=2,
            peer_site_id=1,
            outbound_relay_host="127.0.0.1",
            outbound_relay_port=relay_port,
        )
        await b.start()
        await a.start()
        try:
            for _ in range(80):
                if a._handshake_complete and b._handshake_complete:
                    break
                await asyncio.sleep(0.05)
            assert a._handshake_complete and b._handshake_complete
            assert peer_a.session_ready and peer_b.session_ready
            assert a.status()["via_relay"] is True
            assert relay.status()["forwarded"] >= 1

            # KEYUP through the relay as opaque ARCR → ARC1.
            assert a._transport is not None
            a._sendto(_media(keyup=True))
            for _ in range(40):
                if peer_b.keyed:
                    break
                await asyncio.sleep(0.05)
            assert peer_b.keyed is True
            assert any(
                isinstance(e, RemoteKeyed) and e.node_id == LINK_ARC_NODE and e.keyed for e in sink_b.events
            )
        finally:
            await a.stop()
            await b.stop()
            await relay.stop()

    asyncio.run(scenario())
