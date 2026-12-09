"""Arc site static key must not leave the box (ADR 0011 §10 / #393)."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from api.assets import AudioAssetStore
from api.config_privacy import keep_write_only_secrets, redact_config_secrets, redact_snapshot_secrets
from api.service import RepeaterService
from controller.config import RepeaterConfig
from controller.config.facets.arc import ArcPeerPin


SECRET = "a" * 64


def _client(tmp_path: Path, **config) -> TestClient:
    service = RepeaterService(config=RepeaterConfig(callsign="W1AW", **config))
    app = create_app(
        service=service,
        start_background_tick=False,
        assets_store=AudioAssetStore(tmp_path / "audio"),
        log_path=tmp_path / "test.log",
    )
    return TestClient(app), service


def test_redact_helpers_blank_the_key():
    flat = {"arc_site_static_key": SECRET, "arc_enabled": True}
    assert redact_config_secrets(flat)["arc_site_static_key"] == ""
    assert flat["arc_site_static_key"] == SECRET
    snap = redact_snapshot_secrets({"config": flat, "macros": []})
    assert snap["config"]["arc_site_static_key"] == ""


def test_blank_put_keeps_saved_key(tmp_path: Path):
    client, service = _client(tmp_path, arc_site_static_key=SECRET)
    assert client.get("/api/config").json()["arc_site_static_key"] == ""
    response = client.put("/api/config", json={"arc_enabled": True, "arc_site_static_key": ""})
    assert response.status_code == 200
    assert response.json()["arc_site_static_key"] == ""
    assert service.saved_config.arc_site_static_key == SECRET
    assert "SECRET" not in response.text and SECRET not in response.text


def test_clear_flag_wipes_saved_key(tmp_path: Path):
    client, service = _client(tmp_path, arc_site_static_key=SECRET)
    response = client.put("/api/config", json={"clear_arc_site_static_key": True})
    assert response.status_code == 200
    assert service.saved_config.arc_site_static_key == ""


def test_snapshot_export_redacts_key(tmp_path: Path):
    client, service = _client(tmp_path, arc_site_static_key=SECRET)
    body = client.get("/api/snapshot").json()
    assert body["config"]["arc_site_static_key"] == ""
    assert service.saved_config.arc_site_static_key == SECRET


def test_keep_write_only_secrets_semantics():
    assert "arc_site_static_key" not in keep_write_only_secrets({"arc_site_static_key": ""})
    assert keep_write_only_secrets({"arc_site_static_key": None})["arc_site_static_key"] == ""
    assert keep_write_only_secrets({"arc_site_static_key": SECRET})["arc_site_static_key"] == SECRET


def test_multi_peer_status_rows(tmp_path: Path):
    peers = [
        ArcPeerPin(host="10.0.0.2", port=4497, site_id=2, label="north", enabled=True),
        ArcPeerPin(host="10.0.0.3", port=4498, site_id=3, label="south", enabled=True),
    ]
    client, _ = _client(tmp_path, arc_enabled=True, arc_peers=peers)
    status = client.get("/api/arc").json()
    assert len(status["peers"]) == 2
    assert status["peers"][0]["primary"] is True
    assert status["peers"][0]["label"] == "north"
    assert status["peers"][1]["primary"] is False
    assert status["peer_host"] == "10.0.0.2"
    assert status["allstar_gateway"]["phase"] == 5
    assert status["allstar_gateway"]["wired"] is False
    assert status["dmr_gateway"]["phase"] == 3
    assert status["echolink_gateway"]["phase"] == 3
    assert status["site_static_key_set"] is False
