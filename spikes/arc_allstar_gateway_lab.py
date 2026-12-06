"""Arc ↔ AllStar USRP gateway lab (#393 phases 2–3) — simulated peers only.

Localhost Arc peer ↔ gateway ↔ fake ASL USRP node. No GPIO, no PTT, no RF.

    PYTHONPATH=src python3 spikes/arc_allstar_gateway_lab.py

Exit 0 prints OK. Does not prove RF safety — only that KEYUP/media translate
both ways and path death unkeys both faces.
"""
from __future__ import annotations

import asyncio

import numpy as np

from api.arc_allstar_gateway import ArcAllStarGateway
from contracts.arc import ArcCodec, ArcMediaPacket, parse_media_packet
from link.usrp import FRAME_SAMPLES, decode, encode_voice


class Fake(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.q: asyncio.Queue = asyncio.Queue()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.q.put_nowait(data)

    def send(self, data: bytes, port: int) -> None:
        self.transport.sendto(data, ("127.0.0.1", port))

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()


def pcm(value: int = 1500) -> bytes:
    return np.full(FRAME_SAMPLES, value, dtype="<i2").tobytes()


async def run() -> str:
    loop = asyncio.get_running_loop()
    arc_peer, usrp_node = Fake(), Fake()
    await loop.create_datagram_endpoint(lambda: arc_peer, local_addr=("127.0.0.1", 0))
    await loop.create_datagram_endpoint(lambda: usrp_node, local_addr=("127.0.0.1", 0))
    arc_port = arc_peer.transport.get_extra_info("sockname")[1]
    usrp_port = usrp_node.transport.get_extra_info("sockname")[1]

    gw = ArcAllStarGateway({"arc_allstar_gateway_enabled": True})
    bound = await gw.start_lab(
        arc_peer=("127.0.0.1", arc_port),
        usrp_node=("127.0.0.1", usrp_port),
        session_id=1,
        from_site_id=1,
    )
    arc_listen = bound["arc_listen"][1]
    usrp_listen = bound["usrp_listen"][1]

    media = ArcMediaPacket(
        seq=1,
        session_id=1,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=20,
        payload=pcm(1111),
        keyup=True,
    )
    arc_peer.send(media.pack(), arc_listen)
    usrp_pkt = decode(await asyncio.wait_for(usrp_node.q.get(), 2))
    assert usrp_pkt and usrp_pkt.keyup

    usrp_node.send(encode_voice(2, pcm(2222)), usrp_listen)
    back = parse_media_packet(await asyncio.wait_for(arc_peer.q.get(), 2))
    assert back and back.keyup and int(np.frombuffer(back.payload, dtype="<i2")[0]) == 2222

    gw.path_death()
    death_u = decode(await asyncio.wait_for(usrp_node.q.get(), 2))
    death_a = parse_media_packet(await asyncio.wait_for(arc_peer.q.get(), 2))
    assert death_u and not death_u.keyup
    assert death_a and death_a.end

    await gw.stop()
    arc_peer.close()
    usrp_node.close()
    return "OK arc↔usrp lab: KEYUP both ways + path-death unkey"


if __name__ == "__main__":
    print(asyncio.run(run()))
