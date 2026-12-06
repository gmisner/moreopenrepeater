import asyncio
import dataclasses
import queue

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.service import RepeaterService
from audio_io.capture import capture_input
from controller.state_machine import RepeaterConfig

from test_link_radio import CONFIG, Rig
from test_live_audio import RATE, FakeCM108, make_live


def fake_capture(level=0.1, seen=None, owner=None):
    def capture(device, seconds, sample_rate):
        if seen is not None:
            seen.append({"device": device, "engine_free": owner is None or owner.engine is None})
        return np.full(int(sample_rate * seconds), level, dtype=np.float32), sample_rate

    return capture


def test_local_sample_releases_the_engine_and_reopens_it():
    cm108 = FakeCM108()
    config = RepeaterConfig(audio_enabled=True, audio_input_device="Repeater In")
    live, _service, _clock, engines = make_live(config, cm108=cm108)
    seen = []
    live._capture_input = fake_capture(seen=seen, owner=live)

    samples, rate = asyncio.run(live.sample_raw_rx(1.0))

    assert rate == RATE and len(samples) == RATE
    assert seen == [{"device": "Repeater In", "engine_free": True}]
    assert len(engines) == 2 and engines[0].running is False
    assert live.engine is engines[1] and live.engine.running
    assert cm108.ptt and cm108.ptt[-1] is False


def test_local_sample_reopens_the_engine_when_the_capture_fails():
    live, _service, _clock, engines = make_live(RepeaterConfig(audio_enabled=True))

    def broken(device, seconds, sample_rate):
        raise OSError("Device unavailable")

    live._capture_input = broken
    with pytest.raises(RuntimeError, match="couldn't record"):
        asyncio.run(live.sample_raw_rx(1.0))
    assert live.engine is engines[-1] and live.engine.running


def test_local_sample_refuses_while_transmitting():
    live, service, _clock, engines = make_live(RepeaterConfig(audio_enabled=True))
    service.ptt_active = True
    with pytest.raises(RuntimeError, match="transmitting"):
        asyncio.run(live.sample_raw_rx(1.0))
    assert len(engines) == 1 and live.engine.running


def test_local_sample_needs_live_audio():
    live, _service, _clock, _engines = make_live(RepeaterConfig(audio_enabled=False))
    with pytest.raises(RuntimeError, match="live audio"):
        asyncio.run(live.sample_raw_rx(1.0))


def test_link_sample_releases_the_linked_engine_and_reopens_it():
    cm108 = FakeCM108()
    rig = Rig(dataclasses.replace(CONFIG, link_radio_ptt="cm108"), cm108=cm108)
    repeater_engine = rig.live.engine
    first = rig.link.engine
    seen = []
    rig.link._capture_input = fake_capture(seen=seen, owner=rig.link)

    asyncio.run(rig.link.sample_raw_rx(1.0))

    assert seen == [{"device": "Link In", "engine_free": True}]
    assert first.running is False
    assert rig.link.engine is not first and rig.link.engine.running
    assert rig.live.engine is repeater_engine and repeater_engine.processor._port is not None
    assert cm108.ptt[-1] is False


def test_link_sample_needs_the_linked_radio():
    rig = Rig(dataclasses.replace(CONFIG, link_radio_enabled=False))
    with pytest.raises(RuntimeError, match="linked radio"):
        asyncio.run(rig.link.sample_raw_rx(1.0))


class FakeInputStream:
    def __init__(self, sample_rate, block_size, input_queue, device=None):
        self.sample_rate = 8000
        self.block_size = 160
        self.queue = input_queue
        self.stopped = False

    def start(self):
        for _ in range(60):
            self.queue.put_nowait(np.full((self.block_size, 1), 0.25, dtype=np.float32))

    def stop(self):
        self.stopped = True


def test_capture_input_records_at_the_device_rate():
    streams = []

    def factory(*args, **kwargs):
        streams.append(FakeInputStream(*args, **kwargs))
        return streams[-1]

    samples, rate = capture_input("Repeater In", 1.0, RATE, stream_factory=factory)
    assert rate == 8000 and len(samples) == 8000
    assert streams[0].stopped and isinstance(streams[0].queue, queue.Queue)


def make_client():
    service = RepeaterService(config=RepeaterConfig(callsign="W1AW"), clock=lambda: 0.0)
    app = create_app(service=service, start_background_tick=False)
    return TestClient(app), service, app


def test_sample_endpoint_is_409_when_audio_is_off():
    client, _service, _app = make_client()
    response = client.post("/api/audio/troubleshoot/sample", json={"side": "local", "seconds": 1})
    assert response.status_code == 409
    assert "live audio" in response.json()["detail"].lower()


def test_sample_endpoint_is_409_for_a_link_side_that_is_off():
    client, _service, _app = make_client()
    response = client.post("/api/audio/troubleshoot/sample", json={"side": "link", "seconds": 1})
    assert response.status_code == 409
    assert "linked radio" in response.json()["detail"].lower()


def test_sample_endpoint_scores_the_capture_and_reports_the_engine_back():
    client, _service, app = make_client()
    calls = []

    class RunningEngine:
        running = True

    async def fake_sample(seconds):
        calls.append(seconds)
        app.state.live_audio.engine = RunningEngine()
        return np.full(RATE, 10 ** (-60 / 20), dtype=np.float32), RATE

    app.state.live_audio.sample_raw_rx = fake_sample  # type: ignore[method-assign]
    response = client.post("/api/audio/troubleshoot/sample", json={"side": "local", "seconds": 2})
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == [2.0]
    assert body["side"] == "local" and body["engine_restored"] is True
    assert round(body["rms_dbfs"]) == -60


@pytest.mark.parametrize("seconds", [0.5, 6])
def test_sample_endpoint_bounds_the_length(seconds):
    client, _service, _app = make_client()
    response = client.post("/api/audio/troubleshoot/sample", json={"side": "local", "seconds": seconds})
    assert response.status_code == 422
