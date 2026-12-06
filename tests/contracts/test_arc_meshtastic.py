"""Phase-0 Meshtastic → Arc telemetry mapper (no hardware)."""
from contracts.arc import ServiceClass, encode_arc_signal_cbor, parse_arc_signal
from contracts.arc_meshtastic import map_meshtastic_telemetry


def test_maps_device_metrics_and_position():
    report = map_meshtastic_telemetry(
        device_metrics={
            "battery_level": 87,
            "voltage": 4.05,
            "channel_utilization": 12.5,
            "air_util_tx": 3.2,
            "uptime_seconds": 3600,
            "ignored": "skip-me",
        },
        latitude=41.71,
        longitude=-72.72,
        status_text="  repeater shed  ",
        from_site="site_a",
        to_site="site_b",
    )
    assert report.method == "telemetry.report"
    assert report.plane == "telemetry"
    assert report.latitude == 41.71
    assert report.longitude == -72.72
    assert report.status_text == "repeater shed"
    names = {r.name: r for r in report.readings}
    assert names["battery_pct"].value == 87.0
    assert names["voltage"].unit == "V"
    assert names["uptime_s"].value == 3600.0
    assert "ignored" not in names


def test_skips_bad_metrics_and_clips_status():
    report = map_meshtastic_telemetry(
        device_metrics={"battery_level": "not-a-number", "voltage": None},
        status_text="x" * 200,
        service_class=ServiceClass.AMATEUR,
    )
    assert report.readings == []
    assert len(report.status_text) == 120


def test_round_trips_through_cbor_and_parse():
    report = map_meshtastic_telemetry(device_metrics={"battery_level": 50})
    again = parse_arc_signal(report.model_dump(mode="json"))
    assert again.readings[0].name == "battery_pct"
    encoded = encode_arc_signal_cbor(report)
    assert len(encoded) > 8
