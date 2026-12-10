"""Arc ↔ DMR gateway — phases 1–3 (#393 / ADR 0012)."""
from __future__ import annotations

import asyncio

import numpy as np

from api.arc_dmr_gateway import GMRS_REFUSE, ArcDmrGateway, gateway_status
from contracts.arc import ArcCodec, ArcMediaPacket, parse_media_packet
from link.usrp import FRAME_SAMPLES, decode, encode_voice


class FakePeer(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.received: asyncio.Queue = asyncio.Queue()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.received.put_nowait(data)

    def send(self, data: bytes, port: int) -> None:
        self.transport.sendto(data, ("127.0.0.1", port))

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()


def pcm_frame(value: int = 1000) -> bytes:
    return np.full(FRAME_SAMPLES, value, dtype="<i2").tobytes()


def arc_voice(seq: int, session_id: int = 1, value: int = 1000) -> ArcMediaPacket:
    return ArcMediaPacket(
        seq=seq,
        session_id=session_id,
        from_site_id=7,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=seq * 20,
        payload=pcm_frame(value),
        keyup=True,
    )


async def wait_until(condition, timeout=3.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        assert loop.time() < deadline, "timed out"
        await asyncio.sleep(0.01)


def test_status_phase6_defaults():
    status = gateway_status({})
    assert status["enabled"] is False
    assert status["phase"] == 6
    assert status["wired"] is False
    assert status["wanted"] is False
    assert status["link_audio"] == "dedicated"
    assert status["profile"] == "openarc.dmr.v0"
    assert status["link"]["enabled"] is False

    on = gateway_status({"arc_dmr_gateway_enabled": True, "arc_dmr_link_mirror": True})
    assert on["enabled"] is True
    assert on["wanted"] is True
    assert on["refused"] is None
    assert on["link"]["enabled"] is True
    assert on["link"]["attached"] is False


def test_gmrs_refuses_voice_gateway():
    gw = ArcDmrGateway({"arc_dmr_gateway_enabled": True, "gmrs_mode": True})
    assert gw.wanted() is False
    assert gw.refuse_reason() == GMRS_REFUSE

    async def scenario():
        try:
            await gw.start_lab(arc_peer=("127.0.0.1", 1), usrp_node=("127.0.0.1", 1))
            raise AssertionError("expected GMRS refuse")
        except RuntimeError as exc:
            assert GMRS_REFUSE in str(exc)

    asyncio.run(scenario())


def test_lab_keyup_media_both_ways_and_path_death():
    async def scenario():
        loop = asyncio.get_running_loop()
        arc_peer, usrp_node = FakePeer(), FakePeer()
        await loop.create_datagram_endpoint(lambda: arc_peer, local_addr=("127.0.0.1", 0))
        await loop.create_datagram_endpoint(lambda: usrp_node, local_addr=("127.0.0.1", 0))
        arc_peer_port = arc_peer.transport.get_extra_info("sockname")[1]
        usrp_node_port = usrp_node.transport.get_extra_info("sockname")[1]

        gw = ArcDmrGateway({"arc_dmr_gateway_enabled": True})
        bound = await gw.start_lab(
            arc_peer=("127.0.0.1", arc_peer_port),
            usrp_node=("127.0.0.1", usrp_node_port),
            session_id=42,
            from_site_id=7,
        )
        assert gw.status()["wired"] is True
        arc_listen_port = bound["arc_listen"][1]
        usrp_listen_port = bound["usrp_listen"][1]

        arc_peer.send(arc_voice(1, session_id=42, value=1200).pack(), arc_listen_port)
        usrp_pkt = decode(await asyncio.wait_for(usrp_node.received.get(), 2))
        assert usrp_pkt is not None and usrp_pkt.keyup
        await wait_until(lambda: gw.status()["arc_keyed"] is True)

        usrp_node.send(encode_voice(10, pcm_frame(2000)), usrp_listen_port)
        arc_media = parse_media_packet(await asyncio.wait_for(arc_peer.received.get(), 2))
        assert arc_media is not None and arc_media.keyup
        assert arc_media.session_id == 42
        await wait_until(lambda: gw.status()["usrp_keyed"] is True)

        while not arc_peer.received.empty():
            arc_peer.received.get_nowait()
        while not usrp_node.received.empty():
            usrp_node.received.get_nowait()
        usrp_out, arc_out = gw.path_death()
        assert usrp_out and arc_out and arc_out[0].end
        assert gw.status()["arc_keyed"] is False
        assert gw.status()["usrp_keyed"] is False

        await gw.stop()
        assert gw.status()["wired"] is False
        arc_peer.close()
        usrp_node.close()

    asyncio.run(scenario())
