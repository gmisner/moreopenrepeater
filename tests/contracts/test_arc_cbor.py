from contracts import new_id, utc_now
from contracts.arc import (
    LinkConnect,
    MediaOffer,
    ServiceClass,
    SessionHello,
    TelemetryReport,
    decode_arc_signal_cbor,
    encode_arc_signal_cbor,
)
from contracts.arc_cbor import CborError, dumps, loads
import pytest


def test_cbor_round_trips_primitives_and_maps():
    value = {"a": 1, "b": True, "c": None, "d": [1.5, "x"], "e": False}
    assert loads(dumps(value)) == value


def test_cbor_rejects_trailing_bytes():
    with pytest.raises(CborError):
        loads(dumps(1) + b"\x00")


def test_session_hello_cbor_round_trip():
    hello = SessionHello(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_a",
        to_site="site_b",
        service_class=ServiceClass.AMATEUR,
        site_id=1,
        media_offer=MediaOffer(codecs=["opus_nb"]),
    )
    again = decode_arc_signal_cbor(encode_arc_signal_cbor(hello))
    assert again == hello


def test_link_connect_and_telemetry_cbor():
    link = LinkConnect(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=1,
        from_site="site_a",
        to_site="site_b",
        service_class=ServiceClass.AMATEUR,
    )
    telem = TelemetryReport(
        schema_version=1,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=2,
        from_site="site_a",
        to_site="site_b",
        service_class=ServiceClass.AMATEUR,
        status_text="on generator",
        frequency_mhz=146.94,
        readings=[{"name": "pa_temp_c", "value": 41.0, "unit": "C"}],
    )
    assert decode_arc_signal_cbor(encode_arc_signal_cbor(link)).method == "link.connect"
    again = decode_arc_signal_cbor(encode_arc_signal_cbor(telem))
    assert again.status_text == "on generator"
    assert again.readings[0].value == 41.0
