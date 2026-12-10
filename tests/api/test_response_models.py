"""Response models must declare every key their handler returns.

FastAPI filters a route's result through its ``response_model`` and silently drops anything the model does not
declare (#251, #465). The dashboard then never sees the field and nothing logs it. These tests run the real routes
and compare what the handler returned with what the model declares, so adding a key to a status dict without
declaring it fails here.
"""

import dataclasses
import tempfile
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from api.app import create_app
from api.config_privacy import redact_config_secrets
from api.link_radio import LinkRadio
from api.monitor_receiver import MonitorReceiverService
from api.models import ConfigResponse, StatusResponse
from api.remote_base import RemoteBase
from api.service import RepeaterService
from controller.state_machine import RepeaterConfig
from response_model_guard import assert_model_declares, dropped_keys, recorded_handler_results
from test_live_audio import make_live


def client_for(**kwargs) -> TestClient:
    tmp = Path(tempfile.mkdtemp())
    return TestClient(create_app(start_background_tick=False, log_path=tmp / "t.log", **kwargs))


# --- #251: the audio engine status keeps its PTT error and retry countdown ------------------------


def test_audio_engine_route_serves_ptt_error_and_retry_countdown():
    live, service, _clock, _engines = make_live()
    live._stopped_ptt_error = "CM108 PTT device went away"
    live._retry_at = live._monotonic() + 7.5

    body = client_for(service=service, live_audio=live).get("/api/audio/engine").json()

    assert body["ptt_error"] == "CM108 PTT device went away"
    assert 0 < body["retry_in_seconds"] <= 7.5


def test_audio_engine_route_reports_no_ptt_error_and_no_retry_when_healthy():
    live, service, _clock, _engines = make_live()

    body = client_for(service=service, live_audio=live).get("/api/audio/engine").json()

    assert body["ptt_error"] is None and body["retry_in_seconds"] is None


# --- the helper itself ------------------------------------------------------------------------------


class Inner(BaseModel):
    a: int


class Outer(BaseModel):
    name: str
    inner: Optional[Inner] = None
    items: list[Inner] = []
    renamed: int = Field(default=0, alias="wire_name")


def test_helper_names_top_level_nested_and_list_item_keys():
    raw = {"name": "x", "extra": 1, "inner": {"a": 1, "b": 2}, "items": [{"a": 1}, {"a": 2, "c": 3}]}

    assert dropped_keys(raw, Outer) == ["extra", "inner.b", "items[].c"]


def test_helper_accepts_declared_keys_aliases_and_optional_nones():
    assert dropped_keys({"name": "x", "wire_name": 3, "inner": None, "items": []}, Outer) == []


def test_helper_looks_through_a_list_response_model():
    assert dropped_keys([{"a": 1}, {"a": 2, "z": 3}], list[Inner]) == ["[].z"]


def test_helper_leaves_models_that_allow_extra_keys_alone():
    class Open(BaseModel):
        model_config = ConfigDict(extra="allow")
        a: int

    assert dropped_keys({"a": 1, "anything": 2}, Open) == []


def test_assert_model_declares_fails_naming_the_dropped_keys():
    with pytest.raises(AssertionError, match=r"silently drop \['extra', 'inner.b'\].*Outer"):
        assert_model_declares({"name": "x", "extra": 1, "inner": {"a": 1, "b": 2}}, Outer)


def test_an_internal_key_needs_a_reason_and_a_stale_entry_is_reported():
    assert_model_declares({"name": "x", "extra": 1}, Outer, internal={"extra": "served by another endpoint"})
    with pytest.raises(AssertionError, match="needs a reason"):
        assert_model_declares({"name": "x", "extra": 1}, Outer, internal={"extra": ""})
    with pytest.raises(AssertionError, match="drop nothing now"):
        assert_model_declares({"name": "x"}, Outer, internal={"extra": "gone"})


# --- every parameterless GET route with a response model --------------------------------------------

# A key a handler returns on purpose that its response model does not serve, as {route path: {key path: reason}}.
# Keep this empty if you can: declare the field on the model instead.
INTERNAL_KEYS: dict[str, dict[str, str]] = {}


def _get_routes_with_models(app):
    for route in app.routes:
        model = getattr(route, "response_model", None)
        if model is None or "GET" not in getattr(route, "methods", ()) or "{" in route.path:
            continue
        yield route.path, model


def test_no_get_route_drops_a_key_its_handler_returns(monkeypatch):
    app = create_app(start_background_tick=False, log_path=Path(tempfile.mkdtemp()) / "t.log")
    client = TestClient(app)
    checked = []

    with recorded_handler_results(monkeypatch) as results:
        for path, model in _get_routes_with_models(app):
            results.clear()
            client.get(path)
            if not results:  # needs a query parameter, or the feature is not set up here
                continue
            assert_model_declares(results[0], model, where=f"GET {path}", internal=INTERNAL_KEYS.get(path))
            checked.append(path)

    # The walker must really have served the status routes, or it guards nothing.
    assert {"/api/audio/engine", "/api/gpio", "/api/links", "/api/autopatch", "/api/allstar", "/api/time"} <= set(checked)


# --- routes whose handler builds the model itself, so the route never sees the raw dict --------------

# What the producers return that the model does not serve, with the reason.
LINK_RADIO_INTERNAL = {
    "crossing": "served by GET /api/audio/diagnostics, which reads LinkRadio.status() itself",
    "stream_restarted_seconds_ago": "served by GET /api/audio/diagnostics, which reads LinkRadio.status() itself",
    "stream_restarts": "served by GET /api/audio/diagnostics, which reads LinkRadio.status() itself",
    "ptt_keyed_count": "served by GET /api/audio/diagnostics, which reads LinkRadio.status() itself",
    "ptt_last_keyed_seconds_ago": "served by GET /api/audio/diagnostics, which reads LinkRadio.status() itself",
}


def _record_status(monkeypatch, *classes) -> list[dict]:
    """Record every ``status()`` dict these classes return while a request is served."""
    seen: list[dict] = []
    for cls in classes:
        original = cls.status

        def wrapper(self, *args, _original=original, **kwargs):
            result = _original(self, *args, **kwargs)
            seen.append(result)
            return result

        monkeypatch.setattr(cls, "status", wrapper)
    return seen


@pytest.mark.parametrize(
    ("path", "producers", "internal"),
    [
        ("/api/link-radio", (LinkRadio, RemoteBase), LINK_RADIO_INTERNAL),
        ("/api/monitor-receiver", (MonitorReceiverService,), {}),
    ],
)
def test_models_a_handler_builds_itself_declare_what_the_producers_return(monkeypatch, path, producers, internal):
    app = create_app(start_background_tick=False, log_path=Path(tempfile.mkdtemp()) / "t.log")
    seen = _record_status(monkeypatch, *producers)

    assert TestClient(app).get(path).status_code == 200

    model = dict(_get_routes_with_models(app))[path]
    assert len(seen) == len(producers), f"GET {path} did not call {[p.__name__ for p in producers]}.status()"
    merged = {key: value for result in seen for key, value in result.items()}
    assert_model_declares(merged, model, where=f"GET {path}", internal=internal)


# --- the snapshot and config responses are built from dataclasses, not served as a dict --------------


def test_status_and_config_models_declare_every_snapshot_and_config_key():
    service = RepeaterService(config=RepeaterConfig(callsign="W1AW"))

    assert_model_declares(dataclasses.asdict(service.snapshot()), StatusResponse, where="GET /api/status")
    assert_model_declares(
        redact_config_secrets(service.saved_config.to_flat_dict()), ConfigResponse, where="GET /api/config"
    )
