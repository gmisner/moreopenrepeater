"""Contracted service health for the Alerts & health ops page."""
from __future__ import annotations

from pathlib import Path

import httpx

from api.service_health import collect_services, core_service, logd_service, parse_health_report


def test_parse_health_report_keeps_checks_and_worst_state():
    row = parse_health_report(
        {
            "state": "degraded",
            "uptime_s": 12.5,
            "checks": [
                {"name": "controller.tick", "state": "ok"},
                {"name": "audio.engine", "state": "degraded", "error": {"message": "no progress"}},
            ],
        },
        id="core",
        label="Controller",
    )
    assert row["state"] == "degraded" and row["uptime_s"] == 12.5
    assert row["checks"][1] == {"name": "audio.engine", "state": "degraded", "detail": "no progress"}


def test_parse_health_report_rejects_bad_bodies():
    assert parse_health_report(None, id="core", label="Controller")["state"] == "failed"
    assert parse_health_report({"state": "nope"}, id="core", label="Controller")["state"] == "failed"


def test_native_core_is_local_ok():
    row = core_service(remote=False, socket_path=None)
    assert row["id"] == "core" and row["state"] == "ok"
    assert row["detail"] == "runs in this process"


def test_remote_core_uses_socket_health(tmp_path: Path):
    sock = tmp_path / "core.sock"

    def fetch(path, route, *, host, timeout):
        assert path == sock and route == "/health" and host == "core"
        return {
            "state": "failed",
            "uptime_s": 3,
            "checks": [{"name": "controller.tick", "state": "failed", "error": {"message": "stalled"}}],
        }

    row = core_service(remote=True, socket_path=sock, fetch=fetch)
    assert row["state"] == "failed"
    assert row["checks"][0]["detail"] == "stalled"


def test_remote_core_marks_unreachable(tmp_path: Path):
    def fetch(*_args, **_kwargs):
        raise httpx.ConnectError("nope")

    row = core_service(remote=True, socket_path=tmp_path / "core.sock", fetch=fetch)
    assert row["state"] == "failed"
    assert "nope" in (row["detail"] or "")


def test_logd_unavailable_when_not_configured():
    row = logd_service(configured=False, socket_path=None)
    assert row["state"] == "unavailable"
    assert "not set up" in (row["detail"] or "")


def test_logd_short_health_normalizes(tmp_path: Path):
    def fetch(*_args, **_kwargs):
        return {"state": "degraded", "queue": 90}

    row = logd_service(configured=True, socket_path=tmp_path / "query.sock", fetch=fetch)
    assert row["state"] == "degraded"
    assert row["checks"][0]["name"] == "logd.queue"
    assert "90" in (row["checks"][0]["detail"] or "")


def test_collect_services_orders_core_api_logd():
    rows = collect_services(core_remote=False, logd_configured=False)
    assert [row["id"] for row in rows] == ["core", "api", "logd"]
    assert rows[0]["state"] == "ok" and rows[1]["state"] == "ok" and rows[2]["state"] == "unavailable"
