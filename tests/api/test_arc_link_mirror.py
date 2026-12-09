"""Shared Arc link mirror — phase 4 (#393 / ADR 0012)."""
from __future__ import annotations

import asyncio

from api.arc_link_mirror import (
    DISCONNECT_ALL_REFUSED,
    GMRS_REFUSE,
    MIRROR_OFF,
    NOT_ECHOLINK,
    ArcLinkMirror,
    LinkMirrorPolicy,
    target_for_talkgroup,
)
from contracts import new_id, utc_now
from contracts.arc import LinkConnect, LinkDisconnect, LinkDisconnectAll, LinkMode, ServiceClass


class FakeLink:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def connect_target(self, target_id: str, monitor: bool = False) -> None:
        self.calls.append(("connect", target_id, monitor))

    async def disconnect_target(self, target_id: str) -> None:
        self.calls.append(("disconnect", target_id))

    async def disconnect_all(self) -> None:
        self.calls.append(("disconnect_all",))


def _connect(*, tg: int, service=ServiceClass.AMATEUR, mode=LinkMode.TRANSCEIVE) -> LinkConnect:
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


def test_talkgroup_maps_and_echolink_guard():
    policy = LinkMirrorPolicy(talkgroup_to_target={9: "31000"})
    assert target_for_talkgroup(9, policy) == "31000"
    assert target_for_talkgroup(48291, LinkMirrorPolicy()) == "48291"
    assert target_for_talkgroup(0, LinkMirrorPolicy()) is None

    el = LinkMirrorPolicy(require_echolink_node=True)
    assert target_for_talkgroup(3999999, el) == "3999999"
    assert target_for_talkgroup(1999, el) is None


def test_mirror_connect_disconnect_and_refuse_disconnect_all():
    async def scenario():
        client = FakeLink()
        mirror = ArcLinkMirror(policy=LinkMirrorPolicy(enabled=True), client=client)
        ok = await mirror.connect_from_arc(_connect(tg=31000))
        assert ok.ok and ok.target_id == "31000"
        assert client.calls[-1] == ("connect", "31000", False)

        mon = await mirror.connect_from_arc(_connect(tg=1, mode=LinkMode.MONITOR))
        assert mon.ok and client.calls[-1] == ("connect", "1", True)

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
                talkgroup_id=31000,
            )
        )
        assert disc.ok and client.calls[-1] == ("disconnect", "31000")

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
        assert allowed.ok and client.calls[-1] == ("disconnect_all",)

    asyncio.run(scenario())


def test_gmrs_disabled_and_echolink_node_refuse():
    async def scenario():
        client = FakeLink()
        mirror = ArcLinkMirror(policy=LinkMirrorPolicy(enabled=True), client=client)
        gmrs = LinkConnect.model_construct(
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
        result = await mirror.connect_from_arc(gmrs)
        assert not result.ok and result.reason == GMRS_REFUSE and client.calls == []

        off = ArcLinkMirror(policy=LinkMirrorPolicy(enabled=False), client=client)
        assert (await off.connect_from_arc(_connect(tg=1))).reason == MIRROR_OFF

        el = ArcLinkMirror(
            policy=LinkMirrorPolicy(enabled=True, require_echolink_node=True),
            client=client,
        )
        bad = await el.connect_from_arc(_connect(tg=1999))
        assert not bad.ok and bad.reason == NOT_ECHOLINK

    asyncio.run(scenario())
