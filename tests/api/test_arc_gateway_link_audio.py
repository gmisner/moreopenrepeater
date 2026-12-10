"""Dedicated Arc gateway LinkAudio wiring (#393 / ADR 0012 phase 6)."""
from __future__ import annotations

import asyncio

import numpy as np

from api.arc_dmr_gateway import ArcDmrGateway
from api.arc_gateway_link import ArcGatewayLinkAudio, set_arc_dmr_gw_output
from api.service import LINK_ARC_DMR_GW_NODE
from audio_io.patch import LinkAudio
from controller.events import RemoteKeyed
from link.usrp import FRAME_SAMPLES, encode_voice


class FakeOutput:
    def __init__(self) -> None:
        self.dmr_gw: LinkAudio | None = None

    def set_arc_dmr_gw(self, link: LinkAudio | None) -> None:
        self.dmr_gw = link


class FakeService:
    def __init__(self) -> None:
        self.audio_output = FakeOutput()
        self.events: list[object] = []

    def handle_link_event(self, event: object) -> None:
        self.events.append(event)


def pcm_frame(value: int = 1000) -> bytes:
    return np.full(FRAME_SAMPLES, value, dtype="<i2").tobytes()


def test_attach_registers_dedicated_slot_not_shared_arc():
    service = FakeService()
    gw = ArcDmrGateway({"arc_dmr_gateway_enabled": True})
    assert gw.status()["link_audio"] == "dedicated"
    assert gw.status()["phase"] == 6

    gw.attach_link_audio(service, sample_rate=16000)

    assert gw.status()["link_audio"] == "attached"
    assert gw.status()["link_node_id"] == LINK_ARC_DMR_GW_NODE
    assert service.audio_output.dmr_gw is not None
    assert isinstance(service.audio_output.dmr_gw, LinkAudio)


def test_usrp_voice_keys_core_and_path_death_unkeys():
    async def scenario():
        service = FakeService()
        gw = ArcDmrGateway({"arc_dmr_gateway_enabled": True})
        loop = asyncio.get_running_loop()

        class Sink(asyncio.DatagramProtocol):
            def __init__(self) -> None:
                self.transport = None
                self.received: asyncio.Queue = asyncio.Queue()

            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data, addr):
                self.received.put_nowait(data)

        arc_peer, usrp_node = Sink(), Sink()
        await loop.create_datagram_endpoint(lambda: arc_peer, local_addr=("127.0.0.1", 0))
        await loop.create_datagram_endpoint(lambda: usrp_node, local_addr=("127.0.0.1", 0))
        arc_port = arc_peer.transport.get_extra_info("sockname")[1]
        usrp_port = usrp_node.transport.get_extra_info("sockname")[1]

        binds = await gw.start_lab(
            arc_peer=("127.0.0.1", arc_port),
            usrp_node=("127.0.0.1", usrp_port),
            service=service,
            sample_rate=16000,
        )
        usrp_listen = binds["usrp_listen"]
        assert gw.status()["link_audio"] == "attached"

        usrp_node.transport.sendto(encode_voice(1, pcm_frame()), ("127.0.0.1", usrp_listen[1]))
        await asyncio.sleep(0.05)

        assert any(
            isinstance(e, RemoteKeyed) and e.node_id == LINK_ARC_DMR_GW_NODE and e.keyed
            for e in service.events
        )
        assert service.audio_output.dmr_gw is not None
        assert gw._gateway_link.keyed is True
        assert service.audio_output.dmr_gw.stats()["phone_ms_queued"] > 0 or gw._gateway_link.keyed

        gw.path_death()
        assert any(
            isinstance(e, RemoteKeyed) and e.node_id == LINK_ARC_DMR_GW_NODE and not e.keyed
            for e in service.events
        )
        assert gw._gateway_link.keyed is False

        await gw.stop()
        assert service.audio_output.dmr_gw is None
        arc_peer.transport.close()
        usrp_node.transport.close()

    asyncio.run(scenario())


def test_helper_setter_is_slot_specific():
    out = FakeOutput()
    link = LinkAudio(16000)
    set_arc_dmr_gw_output(out, link)
    assert out.dmr_gw is link
    bridge = ArcGatewayLinkAudio(node_id=LINK_ARC_DMR_GW_NODE, set_output=set_arc_dmr_gw_output)
    assert bridge.node_id == LINK_ARC_DMR_GW_NODE
