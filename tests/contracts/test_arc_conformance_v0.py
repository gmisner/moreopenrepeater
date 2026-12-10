"""Arc conformance harness v0 (issue #393).

Named case IDs match docs/research/arc-conformance-v0.md. Draft contracts and
spikes only — not an OEM cert suite and not a production RF path.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from contracts import new_id, utc_now
from contracts.arc import (
    ARC_MAGIC,
    MEDIA_HEADER_SIZE,
    ArcCodec,
    ArcFlags,
    ArcMediaPacket,
    ArcPlane,
    LinkConnect,
    LinkMode,
    MediaOffer,
    PresenceAnnounce,
    ServiceClass,
    SessionAccept,
    SessionHello,
    SessionReject,
    TalkgroupJoin,
    decode_arc_signal_cbor,
    encode_arc_signal_cbor,
    parse_arc_signal,
    parse_common_header,
    parse_media_packet,
    voice_link_allowed,
)

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"


def _signal_base(**overrides):
    values = dict(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_27175",
        to_site="site_1999",
        service_class=ServiceClass.AMATEUR,
    )
    values.update(overrides)
    return values


def _load_spike(name: str):
    path = ROOT / "spikes" / name
    mod_name = name.replace(".py", "")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # dataclasses on 3.14 need the module registered before exec_module.
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_arc_c_001_media_round_trip_rejects_foreign_eye():
    """ARC-C-001: Media pack/parse; non-ARC1 eye rejected."""
    packet = ArcMediaPacket(
        seq=1042,
        session_id=0xA11CE001,
        from_site_id=27175,
        talkgroup_id=0,
        codec=ArcCodec.OPUS_NB,
        frame_ms=20,
        timestamp=8000,
        payload=b"\x01\x02\x03\x04",
        keyup=True,
    )
    raw = packet.pack()
    assert raw[:4] == ARC_MAGIC
    assert len(raw) == MEDIA_HEADER_SIZE + 4
    assert parse_media_packet(raw) == packet
    assert parse_media_packet(b"USRP" + raw[4:]) is None


def test_arc_c_002_end_unkey_without_keyup():
    """ARC-C-002: END unkey without KEYUP is representable."""
    packet = ArcMediaPacket(
        seq=1,
        session_id=1,
        from_site_id=1,
        talkgroup_id=0,
        codec=ArcCodec.LPCM16_8K,
        frame_ms=20,
        timestamp=0,
        payload=b"",
        keyup=False,
        end=True,
    )
    common = parse_common_header(packet.pack())
    assert common is not None
    assert common.plane is ArcPlane.MEDIA
    assert common.flags & ArcFlags.END
    assert not (common.flags & ArcFlags.KEYUP)


def test_arc_c_003_gmrs_refuses_voice_control():
    """ARC-C-003: GMRS refuses link.connect / tg.join voice."""
    assert voice_link_allowed(ServiceClass.AMATEUR)
    assert not voice_link_allowed(ServiceClass.GMRS)
    with pytest.raises(ValidationError, match="gmrs_wireline_forbidden"):
        LinkConnect(**_signal_base(service_class=ServiceClass.GMRS), mode=LinkMode.TRANSCEIVE)
    with pytest.raises(ValidationError, match="gmrs_wireline_forbidden"):
        TalkgroupJoin(**_signal_base(service_class=ServiceClass.GMRS), talkgroup_id=91)
    ok = LinkConnect(**_signal_base(), mode=LinkMode.MONITOR, talkgroup_id=3100)
    assert ok.method == "link.connect"


def test_arc_c_004_gmrs_presence_cannot_advertise_voice():
    """ARC-C-004: GMRS cannot advertise voice_link_allowed on presence."""
    with pytest.raises(ValidationError):
        PresenceAnnounce(
            **_signal_base(service_class=ServiceClass.GMRS, to_site="directory"),
            site_id=1,
            voice_link_allowed=True,
        )
    ok = PresenceAnnounce(
        **_signal_base(service_class=ServiceClass.GMRS, to_site="directory"),
        site_id=1,
        voice_link_allowed=False,
        online=True,
    )
    assert ok.method == "presence.announce"


def test_arc_c_005_session_messages_round_trip():
    """ARC-C-005: Session hello/accept/reject round-trip via adapter."""
    hello = SessionHello(
        **_signal_base(),
        site_id=27175,
        media_offer=MediaOffer(codecs=["opus_nb", "lpcm16_8k"], frame_ms=20),
        capabilities=["tg", "telemetry"],
    )
    accept = SessionAccept(
        **_signal_base(
            request_id=hello.message_id,
            seq=1,
            from_site="site_1999",
            to_site="site_27175",
        ),
        session_id=42,
        codec="opus_nb",
    )
    reject = SessionReject(
        **_signal_base(request_id=hello.message_id, seq=1),
        reason="version.unsupported",
    )
    for original in (hello, accept, reject):
        assert parse_arc_signal(original.model_dump(mode="json")) == original


def test_arc_c_006_signaling_cbor_round_trip():
    """ARC-C-006: Signaling CBOR round-trips typed messages."""
    hello = SessionHello(
        **_signal_base(emitted_at=datetime(2026, 3, 3, 12, 0, 0, tzinfo=timezone.utc)),
        site_id=7,
        media_offer=MediaOffer(codecs=["lpcm16_8k"]),
    )
    raw = encode_arc_signal_cbor(hello)
    assert isinstance(raw, (bytes, bytearray))
    assert raw[:1] != b"{"  # not JSON on the wire
    again = decode_arc_signal_cbor(raw)
    assert again == hello


def test_arc_c_007_secure_lan_spike():
    """ARC-C-007: Noise XX + AEAD media on localhost."""
    pytest.importorskip("cryptography")
    mod = _load_spike("arc_secure_lan_spike.py")
    assert mod.run().startswith("arc secure lan ok")


def test_arc_c_008_relay_opaque_ciphertext():
    """ARC-C-008: Relay forwards opaque bytes; payload need not be ARC1."""
    import socket

    pytest.importorskip("cryptography")
    relay_mod = _load_spike("arc_relay.py")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    relay = relay_mod.OutboundRelay(sock=sock)
    a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    a.bind(("127.0.0.1", 0))
    b.bind(("127.0.0.1", 0))
    a.settimeout(1.0)
    b.settimeout(1.0)
    try:
        relay.handle(relay_mod.RelayPacket(1, 0, b"reg").pack(), a.getsockname())
        relay.handle(relay_mod.RelayPacket(2, 0, b"reg").pack(), b.getsockname())
        secret = b"\x00ciphertext-not-arc1"
        relay.handle(relay_mod.RelayPacket(1, 2, secret).pack(), a.getsockname())
        data, _ = b.recvfrom(65535)
        packet = relay_mod.parse_relay_packet(data)
        assert packet is not None
        assert packet.payload == secret
        assert not secret.startswith(b"ARC1")
    finally:
        a.close()
        b.close()
        sock.close()


def test_arc_c_009_opus_cbor_relay_spike():
    """ARC-C-009: Combined Opus/CBOR/relay spike returns ok."""
    pytest.importorskip("cryptography")
    mod = _load_spike("arc_opus_cbor_relay_spike.py")
    assert mod.run().startswith("arc opus/cbor/relay ok")


def test_arc_c_010_core_and_non_arc_api_avoid_contracts_arc():
    """ARC-C-010: core never imports contracts.arc; API only via peer/UDP path."""
    banned = ("contracts.arc", "contracts.arc_cbor")
    # Peer session / UDP path may parse ARC1; keep the surface small.
    api_allow = {
        SRC / "api" / "arc_peer.py",
        SRC / "api" / "arc_transport.py",
        SRC / "api" / "arc_hub.py",
        SRC / "api" / "arc_allstar_gateway.py",
        SRC / "api" / "arc_allstar_translate.py",
        SRC / "api" / "arc_allstar_ami.py",
        SRC / "api" / "arc_usrp_lab.py",
        SRC / "api" / "arc_link_mirror.py",
        SRC / "api" / "arc_dmr_gateway.py",
        SRC / "api" / "arc_echolink_gateway.py",
    }
    offenders: list[str] = []
    paths = list((SRC / "core").rglob("*.py")) + [
        p for p in (SRC / "api").rglob("*.py") if p not in api_allow
    ]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "contracts.arc" or alias.name.startswith("contracts.arc."):
                        offenders.append(f"{path.relative_to(ROOT)}: import {alias.name}")
                    if alias.name == "contracts.arc_cbor":
                        offenders.append(f"{path.relative_to(ROOT)}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module in banned or module.startswith("contracts.arc."):
                    offenders.append(f"{path.relative_to(ROOT)}: from {module}")
                if module == "contracts":
                    for alias in node.names:
                        if alias.name in ("arc", "arc_cbor"):
                            offenders.append(f"{path.relative_to(ROOT)}: from contracts import {alias.name}")
    assert offenders == []
