"""Arc ↔ AllStar AMI mirror — phase 4 (#393)."""
from __future__ import annotations

import asyncio

from api.arc_allstar_ami import (
    DISCONNECT_ALL_REFUSED,
    GMRS_REFUSE,
    MIRROR_OFF,
    AmiMirrorPolicy,
    ArcAllStarAmiMirror,
    arc_control_hints_from_events,
    asl_node_for_talkgroup,
)
from api.arc_allstar_gateway import ArcAllStarGateway
from contracts.arc import LinkConnect, LinkDisconnect, LinkDisconnectAll, LinkMode, ServiceClass
from contracts import new_id, utc_now
from controller.events import LinkStateChanged, RemoteKeyed


class FakeAmi:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def connect_node(self, node_id: str, monitor: bool = False) -> None:
        self.calls.append(("connect", node_id, monitor))

    async def disconnect_node(self, node_id: str) -> None:
        self.calls.append(("disconnect", node_id))

    async def disconnect_all(self) -> None:
        self.calls.append(("disconnect_all",))


def _link_connect(*, tg: int, service=ServiceClass.AMATEUR, mode=LinkMode.TRANSCEIVE) -> LinkConnect:
    return LinkConnect(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="a",
        to_site="b",
        service_class=service,
        talkgroup_id=tg,
        mode=mode,
    )


def test_talkgroup_maps_to_asl_node():
    policy = AmiMirrorPolicy(talkgroup_to_node={9: "1999"})
    assert asl_node_for_talkgroup(9, policy) == "1999"
    assert asl_node_for_talkgroup(48291, AmiMirrorPolicy()) == "48291"
    assert asl_node_for_talkgroup(0, AmiMirrorPolicy()) is None


def test_mirror_connect_disconnect_and_refuse_disconnect_all():
    async def scenario():
        ami = FakeAmi()
        mirror = ArcAllStarAmiMirror(policy=AmiMirrorPolicy(enabled=True), client=ami)
        ok = await mirror.connect_from_arc(_link_connect(tg=48291))
        assert ok.ok and ok.asl_node == "48291"
        assert ami.calls[-1] == ("connect", "48291", False)

        mon = await mirror.connect_from_arc(_link_connect(tg=1, mode=LinkMode.MONITOR))
        assert mon.ok and ami.calls[-1] == ("connect", "1", True)

        disc = await mirror.disconnect_from_arc(
            LinkDisconnect(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=new_id(),
                seq=1,
                from_site="a",
                to_site="b",
                service_class=ServiceClass.AMATEUR,
                talkgroup_id=48291,
            )
        )
        assert disc.ok and ami.calls[-1] == ("disconnect", "48291")

        refused = await mirror.disconnect_all_from_arc(
            LinkDisconnectAll(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=new_id(),
                seq=2,
                from_site="a",
                to_site="b",
                service_class=ServiceClass.AMATEUR,
            )
        )
        assert not refused.ok and refused.reason == DISCONNECT_ALL_REFUSED

        mirror.policy.allow_disconnect_all = True
        allowed = await mirror.disconnect_all_from_arc(
            LinkDisconnectAll(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=new_id(),
                seq=3,
                from_site="a",
                to_site="b",
                service_class=ServiceClass.AMATEUR,
            )
        )
        assert allowed.ok and ami.calls[-1] == ("disconnect_all",)

    asyncio.run(scenario())


def test_gmrs_and_disabled_refuse():
    async def scenario():
        ami = FakeAmi()
        mirror = ArcAllStarAmiMirror(policy=AmiMirrorPolicy(enabled=True), client=ami)
        # Bypass contract validator — mirror must still refuse GMRS at the adapter.
        gmrs_msg = LinkConnect.model_construct(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            from_site="a",
            to_site="b",
            service_class=ServiceClass.GMRS,
            talkgroup_id=1,
            mode=LinkMode.TRANSCEIVE,
        )
        gmrs = await mirror.connect_from_arc(gmrs_msg)
        assert not gmrs.ok and gmrs.reason == GMRS_REFUSE and ami.calls == []

        off = ArcAllStarAmiMirror(policy=AmiMirrorPolicy(enabled=False), client=ami)
        result = await off.connect_from_arc(_link_connect(tg=1))
        assert not result.ok and result.reason == MIRROR_OFF

    asyncio.run(scenario())


def test_gateway_status_phase5_includes_ami():
    gw = ArcAllStarGateway(
        {
            "arc_allstar_gateway_enabled": True,
            "arc_allstar_ami_mirror": True,
        }
    )
    ami = FakeAmi()
    gw.attach_ami(ami)
    status = gw.status()
    assert status["phase"] == 5
    assert status["ami"]["enabled"] is True
    assert status["ami"]["attached"] is True


def test_arc_hints_from_ami_events():
    hints = arc_control_hints_from_events(
        [
            LinkStateChanged(node_id="1999", linked=True),
            RemoteKeyed(node_id="1999", keyed=True),
            LinkStateChanged(node_id="1999", linked=False),
        ]
    )
    assert [h["method"] for h in hints] == ["link.connect", "remote.keyed", "link.disconnect"]
    assert hints[1]["keyed"] is True
