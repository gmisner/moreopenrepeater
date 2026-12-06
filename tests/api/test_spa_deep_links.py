"""SPA page deep links must return index.html (not FastAPI JSON 404)."""
from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from api.persistence import StateStore
from api.service import RepeaterService
from api.users import UserStore
from controller.state_machine import RepeaterConfig


def test_nav_pages_serve_the_dashboard_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("MOREOPENREPEATER_LOG_PATH", str(tmp_path / "t.log"))
    app = create_app(
        service=RepeaterService(config=RepeaterConfig(callsign="W1AW")),
        start_background_tick=False,
        users=UserStore(),
        stream_store=StateStore(tmp_path / "stream.json"),
    )
    client = TestClient(app)
    for path in ("/arc", "/arc-map", "/dmr", "/winlink", "/datetime", "/dashboard"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/html" in response.headers.get("content-type", "")
        assert "<!doctype html>" in response.text.lower()

    missing = client.get("/not-a-real-page")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Not Found"
