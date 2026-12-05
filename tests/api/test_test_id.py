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


def test_test_id_local_needs_live_audio():
    client, _service, _app = make_client()
    response = client.post("/api/audio/test-id")
    assert response.status_code == 409


def test_test_id_link_needs_linked_radio():
    client, service, _app = make_client()
    service.update_config(audio_enabled=True)
    response = client.post("/api/audio/test-id?side=link")
    assert response.status_code == 409
    assert "linked" in response.json()["detail"].lower()


def test_test_id_link_plays_on_link_engine():
    client, service, app = make_client()
    service.update_config(audio_enabled=True, link_radio_enabled=True)
    played = []

    class FakeLink:
        error = None
        engine = type("E", (), {"running": True})()

        def play_clip(self, clip):
            played.append(clip)

    app.state.link_radio = FakeLink()  # type: ignore[assignment]
    response = client.post("/api/audio/test-id?side=link")
    assert response.status_code == 200, response.text
    assert played == ["id"]
