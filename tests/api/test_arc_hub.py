"""Arc multi-peer UDP hub (#393)."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("noise")

from api.arc_hub import ArcHubPeerSpec, ArcUdpHub
from api.arc_link_aggregate import ArcAggregateSink
from api.arc_peer import ArcPeerSession
from api.service import LINK_ARC_NODE
from controller.events import LinkStateChanged, RemoteKeyed
from contracts.arc import ArcCodec, ArcMediaPacket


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


def test_aggregate_or_across_peers():
    sink = _Sink()
    agg = ArcAggregateSink(sink)
    a = agg.bind("a")
    b = agg.bind("b")
    a.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=True))
    assert sum(isinstance(e, LinkStateChanged) and e.linked for e in sink.events) == 1
    b.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=True))
    assert sum(isinstance(e, LinkStateChanged) and e.linked for e in sink.events) == 1
    a.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=True))
    assert any(isinstance(e, RemoteKeyed) and e.keyed for e in sink.events)
    a.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=False))
    a.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=False))
    # b still linked → aggregate stays up (no down event yet)
    linked_events = [e for e in sink.events if isinstance(e, LinkStateChanged)]
    assert linked_events[-1].linked is True
    b.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=False))
    linked_events = [e for e in sink.events if isinstance(e, LinkStateChanged)]
    assert linked_events[-1].linked is False


def test_hub_two_initiators_handshake_with_two_responders():
    async def scenario():
        sink_left = _Sink()
        sink_right_a = _Sink()
        sink_right_b = _Sink()
        agg_left = ArcAggregateSink(sink_left)
        left_a = ArcPeerSession(agg_left.bind("a"))
        left_b = ArcPeerSession(agg_left.bind("b"))
        right_a = ArcPeerSession(sink_right_a)
        right_b = ArcPeerSession(sink_right_b)

        port_left, port_a, port_b = 46211, 46212, 46213
        hub = ArcUdpHub(
            [
                ArcHubPeerSpec(key="a", host="127.0.0.1", port=port_a, session=left_a),
                ArcHubPeerSpec(key="b", host="127.0.0.1", port=port_b, session=left_b),
            ],
            listen_port=port_left,
            initiator=True,
        )
        # Each far peer is a single-peer hub (responder) for clarity.
        resp_a = ArcUdpHub(
            [ArcHubPeerSpec(key="left", host="127.0.0.1", port=port_left, session=right_a)],
            listen_port=port_a,
            initiator=False,
        )
        resp_b = ArcUdpHub(
            [ArcHubPeerSpec(key="left", host="127.0.0.1", port=port_left, session=right_b)],
            listen_port=port_b,
            initiator=False,
        )
        await resp_a.start()
        await resp_b.start()
        await hub.start()
        try:
            for _ in range(80):
                st = hub.status()
                if st["ready_peers"] == 2:
                    break
                await asyncio.sleep(0.05)
            assert hub.status()["ready_peers"] == 2
            assert left_a.session_ready and left_b.session_ready
            assert right_a.session_ready and right_b.session_ready

            assert hub._transport is not None
            hub._transport.sendto(_media(keyup=True), ("127.0.0.1", port_a))
            for _ in range(40):
                if right_a.keyed:
                    break
                await asyncio.sleep(0.05)
            assert right_a.keyed is True
            assert right_b.keyed is False
        finally:
            await hub.stop()
            await resp_a.stop()
            await resp_b.stop()

    asyncio.run(scenario())
