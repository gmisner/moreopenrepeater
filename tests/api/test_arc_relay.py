"""Arc ARCR ciphertext relay + talkgroup fanout (ADR 0011)."""
from __future__ import annotations

import asyncio

from api.arc_module import ArcModule
from api.arc_relay import (
    FLAG_NONE,
    FLAG_TG_FANOUT,
    FLAG_TG_JOIN,
    FLAG_TG_LEAVE,
    ArcRelayCore,
    ArcRelayServer,
    RelayPacket,
    parse_relay_packet,
)
from controller.config import RepeaterConfig


def test_relay_packet_roundtrip_matches_spike_shape():
    packed = RelayPacket(from_site_id=1, to_site_id=2, payload=b"\x00cipher").pack()
    got = parse_relay_packet(packed)
    assert got is not None
    assert got.from_site_id == 1
    assert got.to_site_id == 2
    assert got.payload == b"\x00cipher"
    assert got.flags == FLAG_NONE


def test_unicast_forwards_opaque_bytes():
    core = ArcRelayCore()
    secret = b"\x00ciphertext-not-arc1"
    assert core.handle(RelayPacket(1, 0, b"reg").pack(), ("127.0.0.1", 10001)) == []
    assert core.handle(RelayPacket(2, 0, b"reg").pack(), ("127.0.0.1", 10002)) == []
    out = core.handle(RelayPacket(1, 2, secret).pack(), ("127.0.0.1", 10001))
    assert len(out) == 1
    packet, dest = out[0]
    assert dest == ("127.0.0.1", 10002)
    parsed = parse_relay_packet(packet)
    assert parsed is not None
    assert parsed.payload == secret
    assert core.forwarded == 1


def test_talkgroup_fanout_to_members_except_sender():
    core = ArcRelayCore()
    tg = 3100
    core.handle(RelayPacket(1, 0, b"reg").pack(), ("10.0.0.1", 1))
    core.handle(RelayPacket(2, 0, b"reg").pack(), ("10.0.0.2", 2))
    core.handle(RelayPacket(3, 0, b"reg").pack(), ("10.0.0.3", 3))
    assert core.handle(RelayPacket(1, tg, b"", flags=FLAG_TG_JOIN).pack(), ("10.0.0.1", 1)) == []
    assert core.handle(RelayPacket(2, tg, b"", flags=FLAG_TG_JOIN).pack(), ("10.0.0.2", 2)) == []
    assert core.handle(RelayPacket(3, tg, b"", flags=FLAG_TG_JOIN).pack(), ("10.0.0.3", 3)) == []

    secret = b"\x01opaque-media-frame"
    out = core.handle(
        RelayPacket(1, tg, secret, flags=FLAG_TG_FANOUT).pack(),
        ("10.0.0.1", 1),
    )
    dests = sorted(dest for _, dest in out)
    assert dests == [("10.0.0.2", 2), ("10.0.0.3", 3)]
    for packet, _ in out:
        parsed = parse_relay_packet(packet)
        assert parsed is not None
        assert parsed.payload == secret
        assert parsed.flags == FLAG_TG_FANOUT
    assert core.forwarded == 2


def test_talkgroup_leave_stops_fanout():
    core = ArcRelayCore()
    tg = 91
    core.handle(RelayPacket(1, 0, b"reg").pack(), ("127.0.0.1", 1))
    core.handle(RelayPacket(2, 0, b"reg").pack(), ("127.0.0.1", 2))
    core.handle(RelayPacket(1, tg, b"", flags=FLAG_TG_JOIN).pack(), ("127.0.0.1", 1))
    core.handle(RelayPacket(2, tg, b"", flags=FLAG_TG_JOIN).pack(), ("127.0.0.1", 2))
    core.handle(RelayPacket(2, tg, b"", flags=FLAG_TG_LEAVE).pack(), ("127.0.0.1", 2))
    out = core.handle(
        RelayPacket(1, tg, b"x", flags=FLAG_TG_FANOUT).pack(),
        ("127.0.0.1", 1),
    )
    assert out == []
    assert core.dropped >= 1


def test_relay_module_off_by_default():
    mod = ArcModule(lambda: RepeaterConfig(arc_enabled=True))
    assert mod.relay_wanted() is False
    assert mod.status()["relay"] is None


def test_relay_server_udp_fanout():
    async def scenario():
        server = ArcRelayServer(listen_host="127.0.0.1", listen_port=0)
        await server.start()
        port = server.listen_port
        loop = asyncio.get_running_loop()

        class _Catch(asyncio.DatagramProtocol):
            def __init__(self) -> None:
                self.got: list[bytes] = []

            def datagram_received(self, data: bytes, addr) -> None:
                self.got.append(data)

        catch_b = _Catch()
        catch_c = _Catch()
        tb, _ = await loop.create_datagram_endpoint(lambda: catch_b, local_addr=("127.0.0.1", 0))
        tc, _ = await loop.create_datagram_endpoint(lambda: catch_c, local_addr=("127.0.0.1", 0))
        ta, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        try:
            addr_b = tb.get_extra_info("sockname")
            addr_c = tc.get_extra_info("sockname")
            relay = ("127.0.0.1", port)
            tg = 42
            ta.sendto(RelayPacket(1, 0, b"reg").pack(), relay)
            tb.sendto(RelayPacket(2, 0, b"reg").pack(), relay)
            tc.sendto(RelayPacket(3, 0, b"reg").pack(), relay)
            await asyncio.sleep(0.05)
            ta.sendto(RelayPacket(1, tg, b"", flags=FLAG_TG_JOIN).pack(), relay)
            tb.sendto(RelayPacket(2, tg, b"", flags=FLAG_TG_JOIN).pack(), relay)
            tc.sendto(RelayPacket(3, tg, b"", flags=FLAG_TG_JOIN).pack(), relay)
            await asyncio.sleep(0.05)
            secret = b"\xfe\xedciphertext"
            ta.sendto(RelayPacket(1, tg, secret, flags=FLAG_TG_FANOUT).pack(), relay)
            for _ in range(40):
                if catch_b.got and catch_c.got:
                    break
                await asyncio.sleep(0.05)
            assert catch_b.got and catch_c.got
            assert parse_relay_packet(catch_b.got[0]).payload == secret
            assert parse_relay_packet(catch_c.got[0]).payload == secret
            assert addr_b and addr_c
            status = server.status()
            assert status["running"] is True
            assert status["forwarded"] >= 2
            assert status["talkgroups"] == 1
        finally:
            ta.close()
            tb.close()
            tc.close()
            await server.stop()

    asyncio.run(scenario())


def test_module_starts_relay_when_configured():
    async def scenario():
        import socket

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()

        cfg = {"arc_enabled": True, "arc_relay_enabled": True, "arc_relay_listen_port": port}
        mod = ArcModule(lambda: cfg)
        assert mod.relay_wanted() is True
        await mod.start_relay()
        try:
            status = mod.status()
            assert status["relay"] is not None
            assert status["relay"]["running"] is True
        finally:
            await mod.stop_relay()
            assert mod.status()["relay"] is None

    asyncio.run(scenario())
