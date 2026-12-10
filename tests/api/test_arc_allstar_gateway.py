"""Arc ↔ AllStar gateway lab — phases 2–3 (#393)."""
from __future__ import annotations

import asyncio

import numpy as np

from api.arc_allstar_gateway import GMRS_REFUSE, ArcAllStarGateway, gateway_status
from api.arc_allstar_translate import (
    FRAME_MS,
    TranslateState,
    arc_media_to_usrp,
    path_death,
    usrp_to_arc_media,
)
from contracts.arc import ArcCodec, ArcMediaPacket, parse_media_packet
from link.usrp import FRAME_BYTES, FRAME_SAMPLES, decode, encode_unkey, encode_voice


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
        frame_ms=FRAME_MS,
        timestamp=seq * FRAME_MS,
        payload=pcm_frame(value),
        keyup=True,
    )


def arc_end(seq: int, session_id: int = 1) -> ArcMediaPacket:
    return ArcMediaPacket(
        seq=seq,
        session_id=session_id,
        from_site_id=7,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=FRAME_MS,
        timestamp=seq * FRAME_MS,
        payload=b"",
        keyup=False,
        end=True,
    )


async def wait_until(condition, timeout=3.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        assert loop.time() < deadline, "timed out"
        await asyncio.sleep(0.01)


def test_status_phase3_defaults():
    status = gateway_status({"arc_allstar_gateway_enabled": True})
    assert status["phase"] == 6
    assert status["enabled"] is True
    assert status["wired"] is False
    assert status["wanted"] is True
    assert status["refused"] is None


def test_gmrs_refuses_voice_gateway():
    gw = ArcAllStarGateway({"arc_allstar_gateway_enabled": True, "gmrs_mode": True})
    assert gw.wanted() is False
    assert gw.refuse_reason() == GMRS_REFUSE
    assert gw.status()["refused"] == GMRS_REFUSE

    async def scenario():
        try:
            await gw.start_lab(arc_peer=("127.0.0.1", 1), usrp_node=("127.0.0.1", 1))
            raise AssertionError("expected GMRS refuse")
        except RuntimeError as exc:
            assert GMRS_REFUSE in str(exc)

    asyncio.run(scenario())


def test_translate_arc_to_usrp_and_back():
    state = TranslateState(session_id=9, from_site_id=3)
    media = arc_voice(1, session_id=9)
    raw = arc_media_to_usrp(media, state)
    assert raw is not None
    packet = decode(raw)
    assert packet is not None and packet.keyup and len(packet.audio) == FRAME_BYTES
    assert state.arc_keyed is True

    back = usrp_to_arc_media(packet, TranslateState(session_id=9, from_site_id=3))
    assert back is not None and back.keyup and back.payload == packet.audio

    unkey_raw = arc_media_to_usrp(arc_end(2, session_id=9), state)
    assert unkey_raw is not None
    unkey = decode(unkey_raw)
    assert unkey is not None and not unkey.keyup
    assert state.arc_keyed is False


def test_path_death_unkeys_both_faces():
    state = TranslateState()
    state.arc_keyed = True
    state.usrp_keyed = True
    usrp_out, arc_out = path_death(state)
    assert len(usrp_out) == 1 and len(arc_out) == 1
    assert decode(usrp_out[0]) is not None and not decode(usrp_out[0]).keyup
    assert arc_out[0].end and not arc_out[0].keyup
    assert state.arc_keyed is False and state.usrp_keyed is False

    empty_u, empty_a = path_death(state)
    assert empty_u == [] and empty_a == []


def test_lab_keyup_media_both_ways_and_path_death():
    async def scenario():
        loop = asyncio.get_running_loop()
        arc_peer = FakePeer()
        usrp_node = FakePeer()
        await loop.create_datagram_endpoint(lambda: arc_peer, local_addr=("127.0.0.1", 0))
        await loop.create_datagram_endpoint(lambda: usrp_node, local_addr=("127.0.0.1", 0))
        arc_peer_port = arc_peer.transport.get_extra_info("sockname")[1]
        usrp_node_port = usrp_node.transport.get_extra_info("sockname")[1]

        gw = ArcAllStarGateway({"arc_allstar_gateway_enabled": True})
        bound = await gw.start_lab(
            arc_peer=("127.0.0.1", arc_peer_port),
            usrp_node=("127.0.0.1", usrp_node_port),
            session_id=42,
            from_site_id=7,
        )
        assert gw.status()["wired"] is True
        arc_listen_port = bound["arc_listen"][1]
        usrp_listen_port = bound["usrp_listen"][1]

        # Arc → USRP
        arc_peer.send(arc_voice(1, session_id=42, value=1200).pack(), arc_listen_port)
        usrp_pkt = decode(await asyncio.wait_for(usrp_node.received.get(), 2))
        assert usrp_pkt is not None and usrp_pkt.keyup
        samples = np.frombuffer(usrp_pkt.audio, dtype="<i2")
        assert int(samples[0]) == 1200
        await wait_until(lambda: gw.status()["arc_keyed"] is True)

        # USRP → Arc
        usrp_node.send(encode_voice(10, pcm_frame(2000)), usrp_listen_port)
        arc_raw = await asyncio.wait_for(arc_peer.received.get(), 2)
        arc_media = parse_media_packet(arc_raw)
        assert arc_media is not None and arc_media.keyup
        assert arc_media.session_id == 42
        assert int(np.frombuffer(arc_media.payload, dtype="<i2")[0]) == 2000
        await wait_until(lambda: gw.status()["usrp_keyed"] is True)

        # Unkey Arc → USRP
        while not usrp_node.received.empty():
            usrp_node.received.get_nowait()
        arc_peer.send(arc_end(2, session_id=42).pack(), arc_listen_port)
        unkey_pkt = decode(await asyncio.wait_for(usrp_node.received.get(), 2))
        assert unkey_pkt is not None and not unkey_pkt.keyup

        # Path death while USRP still keyed
        usrp_node.send(encode_voice(11, pcm_frame(500)), usrp_listen_port)
        await wait_until(lambda: gw.status()["usrp_keyed"] is True)
        while not arc_peer.received.empty():
            arc_peer.received.get_nowait()
        while not usrp_node.received.empty():
            usrp_node.received.get_nowait()

        usrp_out, arc_out = gw.path_death()
        assert usrp_out and arc_out and arc_out[0].end
        assert gw.status()["arc_keyed"] is False
        assert gw.status()["usrp_keyed"] is False
        death_usrp = decode(await asyncio.wait_for(usrp_node.received.get(), 2))
        death_arc = parse_media_packet(await asyncio.wait_for(arc_peer.received.get(), 2))
        assert death_usrp is not None and not death_usrp.keyup
        assert death_arc is not None and death_arc.end

        await gw.stop()
        assert gw.status()["wired"] is False
        arc_peer.close()
        usrp_node.close()

    asyncio.run(scenario())


def test_encode_unkey_matches_lab_shape():
    raw = encode_unkey(99)
    packet = decode(raw)
    assert packet is not None
    assert packet.seq == 99 and not packet.keyup and packet.audio == b""
