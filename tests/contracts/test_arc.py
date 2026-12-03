"""Arc draft contracts (ADR 0010) — no production imports."""
from datetime import datetime
from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

from contracts.arc import (
    ARC_MAGIC,
    MEDIA_HEADER_SIZE,
    ArcCodec,
    ArcFlags,
    ArcMediaPacket,
    ArcPlane,
    LinkConnect,
    LinkMode,
    PresenceAnnounce,
    ServiceClass,
    SessionAccept,
    SessionHello,
    SessionReject,
    TelemetryReport,
    TalkgroupJoin,
    MediaOffer,
    parse_arc_signal,
    parse_common_header,
    parse_media_packet,
    voice_link_allowed,
)
from contracts import new_id, utc_now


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


def test_media_packet_round_trips_and_rejects_usurped_eye():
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
    parsed = parse_media_packet(raw)
    assert parsed == packet
    assert parse_media_packet(b"USRP" + raw[4:]) is None


def test_media_unkey_end_flag():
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


def test_voice_link_allowed_policy():
    assert voice_link_allowed(ServiceClass.AMATEUR)
    assert not voice_link_allowed(ServiceClass.GMRS)


def test_link_connect_refuses_gmrs_voice():
    with pytest.raises(ValidationError, match="gmrs_wireline_forbidden"):
        LinkConnect(**_signal_base(service_class=ServiceClass.GMRS), mode=LinkMode.TRANSCEIVE)


def test_link_connect_amateur_ok():
    msg = LinkConnect(**_signal_base(), mode=LinkMode.MONITOR, talkgroup_id=3100)
    assert msg.method == "link.connect"
    assert msg.plane == "control"


def test_session_hello_accept_reject_round_trip_via_adapter():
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
        **_signal_base(
            request_id=hello.message_id,
            service_class=ServiceClass.GMRS,
            seq=1,
        ),
        reason="gmrs.wireline_forbidden",
    )
    for original in (hello, accept, reject):
        again = parse_arc_signal(original.model_dump(mode="json"))
        assert again == original


def test_session_accept_requires_request_id():
    with pytest.raises(ValidationError):
        SessionAccept(
            **_signal_base(),
            session_id=1,
            codec="opus_nb",
        )


def test_presence_cannot_advertise_voice_under_gmrs():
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


def test_telemetry_without_gps():
    report = TelemetryReport(
        **_signal_base(),
        status_text="on generator",
        frequency_mhz=146.94,
        tone_hz=100.0,
        readings=[{"name": "pa_temp_c", "value": 42.5, "unit": "C"}],
    )
    assert report.latitude is None
    again = parse_arc_signal(report.model_dump(mode="json"))
    assert again.status_text == "on generator"
    assert again.readings[0].name == "pa_temp_c"


def test_tg_join_refuses_gmrs():
    with pytest.raises(ValidationError, match="gmrs_wireline_forbidden"):
        TalkgroupJoin(**_signal_base(service_class=ServiceClass.GMRS), talkgroup_id=91)


def test_naive_emitted_at_rejected():
    with pytest.raises(ValidationError):
        LinkConnect(
            schema_version=1,
            message_id=new_id(),
            emitted_at=datetime(2026, 3, 3, 12, 0, 0),
            boot_id=new_id(),
            seq=0,
            from_site="a",
            to_site="b",
            service_class=ServiceClass.AMATEUR,
        )


def test_lan_loopback_spike_runs():
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from spikes.arc_lan_loopback_spike import run

    assert run().startswith("arc lan loopback ok")
