import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("cryptography")


def _load(name: str):
    path = Path(__file__).resolve().parents[2] / "spikes" / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_opus_cbor_relay_spike_runs():
    mod = _load("arc_opus_cbor_relay_spike.py")
    assert mod.run().startswith("arc opus/cbor/relay ok")


def test_relay_forwards_opaque_bytes_without_arc_parse():
    import socket

    relay_mod = _load("arc_relay.py")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    relay = relay_mod.OutboundRelay(sock=sock)
    a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    a.bind(("127.0.0.1", 0))
    b.bind(("127.0.0.1", 0))
    a.settimeout(1.0)
    b.settimeout(1.0)
    relay.handle(relay_mod.RelayPacket(1, 0, b"reg").pack(), a.getsockname())
    relay.handle(relay_mod.RelayPacket(2, 0, b"reg").pack(), b.getsockname())
    secret = b"\x00ciphertext-not-arc1"
    relay.handle(relay_mod.RelayPacket(1, 2, secret).pack(), a.getsockname())
    # Deliver the forwarded datagram from the relay socket to b by polling once.
    # handle() already sendto'd to b's address.
    data, _ = b.recvfrom(65535)
    packet = relay_mod.parse_relay_packet(data)
    assert packet is not None
    assert packet.payload == secret
    assert not secret.startswith(b"ARC1")
    a.close()
    b.close()
    sock.close()
