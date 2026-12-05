import tempfile
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from api.app import create_app
from api.assets import AudioAssetStore
from api.service import RepeaterService
from controller.state_machine import RepeaterConfig
from playout.renderer import ClipRenderer

RATE = 8000


class FakeTTS:
    name = "fake"

    def synthesize(self, text, voice="", speed=1.0):
        return np.full(RATE, 0.1, dtype=np.float32), RATE


def make_client():
    tmp = Path(tempfile.mkdtemp())
    assets = AudioAssetStore(tmp / "audio")
    renderer = ClipRenderer(assets.path_for, tts=FakeTTS(), sample_rate=RATE)
    service = RepeaterService(config=RepeaterConfig(callsign="W1AW"), clock=lambda: 0.0, renderer=renderer)
    app = create_app(
        service=service,
        start_background_tick=False,
        assets_store=assets,
        log_path=tmp / "t.log",
        renderer=renderer,
    )
    return TestClient(app), service, app


def test_test_ptt_local_needs_running_audio():
    client, _service, _app = make_client()
    response = client.post("/api/audio/test-ptt", json={"side": "local", "seconds": 0.5})
    assert response.status_code == 409
    assert "live audio" in response.json()["detail"].lower() or "running" in response.json()["detail"].lower()


def test_test_ptt_local_pulses_when_engine_ready():
    client, service, app = make_client()
    service.update_config(audio_enabled=True)
    called = []

    def fake_test(seconds):
        called.append(seconds)

    app.state.live_audio.test_ptt = fake_test  # type: ignore[method-assign]
    response = client.post("/api/audio/test-ptt", json={"side": "local", "seconds": 0.5})
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "side": "local", "seconds": 0.5}
    assert called == [0.5]


def test_test_ptt_link_rejects_vox_only_ptt():
    client, service, _app = make_client()
    service.update_config(audio_enabled=True, link_radio_enabled=True, link_radio_ptt="none")
    response = client.post("/api/audio/test-ptt", json={"side": "link", "seconds": 0.5})
    assert response.status_code == 409
    assert "vox" in response.json()["detail"].lower() or "nothing" in response.json()["detail"].lower()


def test_test_ptt_link_pulses():
    client, service, app = make_client()
    service.update_config(audio_enabled=True, link_radio_enabled=True, link_radio_ptt="serial")
    called = []
    app.state.link_radio.test_ptt = lambda seconds: called.append(seconds)  # type: ignore[method-assign]
    response = client.post("/api/audio/test-ptt", json={"side": "link", "seconds": 1.0})
    assert response.status_code == 200, response.text
    assert response.json()["side"] == "link"
    assert called == [1.0]
