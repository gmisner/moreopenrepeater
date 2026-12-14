"""Golden telemetry fixtures for Stage 2 (#228): correlated transmission slices."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts import (
    HealthReport,
    LogEvent,
    PttCommanded,
    PttFeedback,
    SpeakDecision,
    SpeakRequest,
    TransmissionEnded,
    TransmissionStarted,
    core_event_adapter,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def load_timeline():
    manifest = load("transmission_weather_alert.timeline.json")
    return manifest


def test_transmission_weather_alert_timeline_is_internally_consistent():
    manifest = load_timeline()
    tx_id = manifest["transmission_id"]
    req_id = manifest["speak_request_message_id"]

    speak = SpeakRequest.model_validate(load("speak_request.json"))
    decision = SpeakDecision.model_validate(load("speak_decision_accepted.json"))
    assert speak.header.message_id == req_id
    assert decision.header.request_id == req_id
    assert decision.transmission_id == tx_id

    core_events = [core_event_adapter.validate_python(load(name)) for name in manifest["core_messages"][2:]]
    kinds = [e.kind for e in core_events]
    assert kinds == [
        "tx.started",
        "ptt.commanded",
        "ptt.feedback",
        "tx.ended",
    ]

    started = core_events[0]
    assert isinstance(started, TransmissionStarted)
    assert started.transmission_id == tx_id
    assert started.header.correlation_id == tx_id

    commanded = core_events[1]
    feedback = core_events[2]
    ended = core_events[3]
    assert isinstance(commanded, PttCommanded) and isinstance(feedback, PttFeedback)
    assert isinstance(ended, TransmissionEnded)
    assert feedback.header.request_id == commanded.header.message_id
    for event in core_events:
        assert event.header.correlation_id == tx_id
        tid = getattr(event, "transmission_id", None)
        if tid is not None:
            assert tid == tx_id

    # Core message ordering within one boot_id uses seq, then wall clock.
    core_boot = commanded.header.boot_id
    seqs = [e.header.seq for e in core_events if e.header.boot_id == core_boot]
    assert seqs == sorted(seqs)

    log_lines = [LogEvent.model_validate(load(name)) for name in manifest["log_events"]]
    assert log_lines[0].event == "ptt.commanded"
    assert log_lines[0].correlation_id == tx_id
    assert log_lines[1].event == "log.dropped"
    assert "queue_full" in log_lines[1].context["by_reason"]

    health = HealthReport.model_validate(load(manifest["health"]))
    assert health.state.value == "ok"


@pytest.mark.parametrize(
    "name,model",
    [
        ("tx_started.json", TransmissionStarted),
        ("tx_ended_complete.json", TransmissionEnded),
        ("health_report_geo_ok.json", HealthReport),
    ],
)
def test_new_golden_fixtures_parse_and_round_trip(name, model):
    message = model.model_validate(load(name))
    again = model.model_validate_json(message.model_dump_json())
    assert again == message


@pytest.mark.parametrize("name", ["log_event_ptt_commanded.json", "log_event_log_dropped.json"])
def test_log_event_fixtures_are_single_line_safe(name):
    event = LogEvent.model_validate(load(name))
    line = event.to_json_line()
    assert "\n" not in line
    parsed = json.loads(line)
    assert parsed["event"] == event.event


def test_speak_request_correlation_may_differ_from_transmission_id():
    """Upstream module correlation can follow the alert; transmission events use transmission_id."""
    speak = SpeakRequest.model_validate(load("speak_request.json"))
    manifest = load_timeline()
    assert speak.header.correlation_id != manifest["transmission_id"]