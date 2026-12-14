import tempfile
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from api.app import create_app
from api.audio_diagnostics import audio_diagnostics, collect_audio_diagnostics
from api.auth import AuthSettings
from api.service import RepeaterService
from api.service.core_handle import CoreUnavailable
from audio_io.patch import MAX_RADIO_BLOCKS, LinkAudio
from controller.state_machine import RepeaterConfig

from link_rig import RATE, Rig, tone
from test_live_audio import make_live

COUNTERS = ("dropped_input_blocks", "starved_output_blocks", "input_overflows", "output_underflows")


def client_for(**kwargs):
    tmp = Path(tempfile.mkdtemp())
    return TestClient(create_app(start_background_tick=False, log_path=tmp / "t.log", **kwargs))


def test_with_both_engines_off_the_snapshot_says_so():
    service = RepeaterService(config=RepeaterConfig(callsign="W1AW"), clock=lambda: 0.0)
    body = client_for(service=service).get("/api/audio/diagnostics").json()

    assert body["version"] == 1 and body["generated_at"] > 0
    repeater, link = body["repeater"], body["linked_radio"]
    assert (repeater["available"], repeater["enabled"], repeater["running"]) == (True, False, False)
    assert (link["available"], link["enabled"], link["running"]) == (True, False, False)
    assert all(repeater[name] == 0 and link[name] == 0 for name in COUNTERS)
    assert repeater["rx_level_db"] <= -100 and link["rx_level_db"] <= -100
    assert repeater["glitch_events"] == [] and repeater["controller_state"] == "idle"
    assert body["crossing"] is None
    assert body["link_keyups"] == []
    assert body["meta"]["live_audio_enabled"] is False and body["meta"]["link_radio_enabled"] is False
    assert body["meta"]["hints"] == [] and isinstance(body["meta"]["utc_offset_minutes"], int)
    assert body["usb_timeline"]["events"] == []
    err = body["usb_timeline"]["kernel_error"]
    assert err is None or "permission denied" in err


def test_with_only_the_repeater_running_its_counters_and_glitches_are_listed():
    live, service, clock, _engines = make_live()
    live._clock = lambda: clock["now"]
    stream = live.engine._stream
    stream.starved_output_blocks = 2
    live.engine.check_glitches()
    clock["now"] = 5.0
    stream.input_overflows = 1
    live.engine.check_glitches()

    body = client_for(service=service, live_audio=live).get("/api/audio/diagnostics").json()

    repeater = body["repeater"]
    assert repeater["running"] is True and repeater["error"] is None and repeater["sample_rate"] == 16000
    assert (repeater["starved_output_blocks"], repeater["input_overflows"]) == (2, 1)
    assert [event["counter"] for event in repeater["glitch_events"]] == ["input_overflows", "starved_output_blocks"]
    assert repeater["glitch_events"][0] == {
        "at": 5.0, "last_at": 5.0, "counter": "input_overflows", "count": 1, "state": "idle", "transmitting": False,
    }
    assert body["linked_radio"]["enabled"] is False and body["crossing"] is None
    assert body["meta"]["live_audio_enabled"] is True and body["meta"]["link_radio_enabled"] is False


def test_with_both_running_the_link_side_has_all_four_counters_and_the_crossing():
    rig = Rig()
    link_engine = rig.link.engine
    link_engine._stream.input_overflows = 3
    link_engine._stream.output_underflows = 1
    link_engine._stream.dropped_input_blocks = 2
    rig.step_link(tone(blocks=10, hz=700.0))  # the far end keys up; its audio waits for the repeater

    body = client_for(service=rig.service, live_audio=rig.live, link_radio=rig.link).get("/api/audio/diagnostics").json()

    link = body["linked_radio"]
    assert (link["running"], link["receiving"], link["sample_rate"]) == (True, True, RATE)
    assert (link["input_overflows"], link["output_underflows"], link["dropped_input_blocks"]) == (3, 1, 2)
    assert link["rx_level_db"] > -40
    assert body["repeater"]["running"] is True and body["repeater"]["input_overflows"] == 0
    crossing = body["crossing"]
    assert set(crossing) == {"repeater_to_link", "link_to_repeater"}
    assert set(crossing["link_to_repeater"]) == {
        "waiting_blocks", "overwritten_blocks", "moved_blocks", "last_moved_seconds_ago", "queued_ms", "dropped_ms", "played_ms",
    }
    assert crossing["link_to_repeater"]["moved_blocks"] > 0  # the far end's blocks crossed
    assert (link["stream_restarts"], link["ptt_keyed_count"], link["ptt_last_keyed_seconds_ago"]) == (0, 0, None)
    assert body["repeater"]["stream_restarts"] == 0
    assert crossing["link_to_repeater"]["queued_ms"] > 0  # far-end audio moved across, not yet played
    assert body["meta"]["live_audio_enabled"] is True and body["meta"]["link_radio_enabled"] is True
    assert body["meta"]["hints"] == [] and isinstance(body["meta"]["utc_offset_minutes"], int)
    assert body["usb_timeline"]["events"] == []
    err = body["usb_timeline"]["kernel_error"]
    assert err is None or "permission denied" in err


def test_link_radio_endpoint_now_has_the_overflow_and_underflow_counters():
    rig = Rig()
    rig.link.engine._stream.output_underflows = 5
    body = client_for(service=rig.service, live_audio=rig.live, link_radio=rig.link).get("/api/link-radio").json()
    assert body["output_underflows"] == 5 and body["input_overflows"] == 0 and body["sample_rate"] == RATE


def test_diagnostics_needs_sign_in():
    client = client_for(auth_settings=AuthSettings("owner", "hunter2"))
    assert client.get("/api/audio/diagnostics").status_code == 401
    client.post("/api/login", json={"username": "owner", "password": "hunter2"})
    assert client.get("/api/audio/diagnostics").status_code == 200


def test_a_side_that_cannot_be_read_is_unavailable_not_an_error():
    class Away:
        glitches = ()

        def status(self):
            raise CoreUnavailable("the core is not being heard from")

    class Service:
        def snapshot(self):
            raise CoreUnavailable("the core is not being heard from")

    body = collect_audio_diagnostics(Service(), Away(), Away(), now=1.0)
    assert body["repeater"]["available"] is False and body["linked_radio"]["available"] is False
    assert body["repeater"]["controller_state"] is None and body["crossing"] is None


def test_stream_drops_already_tracked_become_hints():
    body = audio_diagnostics(
        {"enabled": True, "lost_for_seconds": 12.4, "retry_in_seconds": 1.0},
        {"enabled": True, "stream_restarted_seconds_ago": 30.0},
        [],
        controller_state="idle",
        now=1.0,
    )
    assert body["repeater"]["lost_for_seconds"] == 12.4
    assert body["meta"]["hints"] == [
        "The repeater's sound card dropped out 12 s ago (USB unplug or reset) and is not back yet.",
        "The linked radio's audio stream died and was restarted 30 s ago (USB unplug or reset).",
    ]
    stale = audio_diagnostics({}, {"enabled": True, "stream_restarted_seconds_ago": 3600.0}, [], controller_state=None, now=1.0)
    assert stale["meta"]["hints"] == []


def test_link_audio_counts_what_each_direction_throws_away():
    crossing = LinkAudio(RATE)
    block = np.full(RATE // 50, 0.1, dtype=np.float32)
    for _ in range(MAX_RADIO_BLOCKS + 2):
        crossing.exchange(block, carrier=True)  # nobody takes them: the oldest are pushed out
    crossing.add_phone(np.zeros(RATE, dtype=np.float32))  # a second of audio, past the half-second limit

    stats = crossing.stats()
    assert stats["radio_blocks_waiting"] == MAX_RADIO_BLOCKS and stats["radio_blocks_overwritten"] == 2
    assert stats["phone_ms_queued"] > 0 and stats["phone_ms_dropped"] == 0  # one chunk is never dropped
    crossing.add_phone(np.zeros(RATE // 10, dtype=np.float32))
    assert crossing.stats()["phone_ms_dropped"] == 1000.0
