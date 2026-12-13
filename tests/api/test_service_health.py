"""Contracted service health for the Alerts & health ops page."""
from __future__ import annotations

from pathlib import Path

import httpx

from api.service_health import (
    ModuleEndpoint,
    allstar_service,
    collect_services,
    core_service,
    logd_service,
    module_tcp_service,
    parse_health_report,
    parse_module_health_env,
    services_attention,
    time_service,
    winlink_service,
)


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


def test_time_omitted_until_status_file_exists():
    assert time_service({"running": True, "synced": True, "updated_at": 1000.0}, status_file_exists=False, now=1000.0) is None
    row = time_service({"running": True, "synced": True, "updated_at": 1000.0}, status_file_exists=True, now=1000.0)
    assert row and row["state"] == "ok"


def test_time_omitted_when_status_is_stale():
    # Leftover status.json after the time profile was turned off must not look like a failure.
    assert (
        time_service(
            {"running": False, "synced": None, "updated_at": 1000.0, "chronyd": False},
            status_file_exists=True,
            now=1000.0 + 10_000,
        )
        is None
    )


def test_time_failed_when_fresh_but_chronyd_down():
    row = time_service(
        {"running": False, "synced": None, "updated_at": 1000.0},
        status_file_exists=True,
        now=1000.0,
    )
    assert row and row["state"] == "failed"
    assert "not running" in (row["detail"] or "")


def test_time_degraded_when_unsynced():
    row = time_service(
        {"running": True, "synced": False, "offset_ms": 1200, "updated_at": 1000.0},
        status_file_exists=True,
        now=1000.0,
    )
    assert row and row["state"] == "degraded"
    assert "1200" in (row["detail"] or "")


def test_winlink_omitted_when_profile_off():
    assert winlink_service({"enabled": False, "checks": [], "problems": []}, present=False) is None


def test_winlink_degraded_when_partial():
    row = winlink_service(
        {
            "enabled": True,
            "problems": ["The packet modem is not accepting connections."],
            "checks": [
                {"id": "gateway_admin", "ok": True, "reason": "Answering."},
                {"id": "modem_kiss", "ok": False, "reason": "Not running."},
            ],
        },
        present=True,
    )
    assert row and row["state"] == "degraded"
    assert row["checks"][1]["state"] == "failed"


def test_allstar_omitted_when_unavailable():
    assert allstar_service({"available": False}) is None
    assert allstar_service(None) is None


def test_allstar_ok_when_available():
    row = allstar_service({"available": True, "error": None, "audio": {"configured": True, "running": True}})
    assert row and row["state"] == "ok"


def test_services_attention_for_degraded_or_failed():
    assert not services_attention([{"state": "ok"}, {"state": "unavailable"}])
    assert services_attention([{"state": "ok"}, {"state": "degraded"}])
    assert services_attention([{"state": "failed"}])


def test_collect_services_appends_optional_modules():
    rows = collect_services(
        core_remote=False,
        logd_configured=False,
        time_container={"running": True, "synced": True, "updated_at": 1000.0},
        time_status_file_exists=True,
        time_now=1000.0,
        allstar_status={"available": True, "error": None, "audio": {"configured": False, "running": False}},
        winlink_status={
            "enabled": True,
            "problems": [],
            "checks": [{"id": "gateway_admin", "ok": True, "reason": "Answering."}],
        },
        winlink_present=True,
    )
    assert [row["id"] for row in rows] == ["core", "api", "logd", "time", "allstar", "winlink"]


def test_parse_module_health_env_skips_bad_entries():
    endpoints = parse_module_health_env(
        "reference@module-reference:9199, bad, other@host:80, dup@h:9200, dup@h:9201, Weird@Id:9300"
    )
    assert endpoints == [
        ModuleEndpoint(id="reference", host="module-reference", port=9199),
        ModuleEndpoint(id="dup", host="h", port=9200),  # second dup id skipped; port 80 / Weird rejected
    ]


def test_module_tcp_service_ok_and_unreachable():
    endpoint = ModuleEndpoint(id="reference", host="module-reference", port=9199)

    def fetch(base_url, path, *, timeout):
        assert base_url == "http://module-reference:9199" and path == "/health" and timeout == 2.0
        return {
            "state": "ok",
            "uptime_s": 9,
            "checks": [{"name": "module.alive", "state": "ok"}],
        }

    row = module_tcp_service(endpoint, fetch=fetch)
    assert row["id"] == "reference" and row["label"] == "Reference module"
    assert row["state"] == "ok" and row["uptime_s"] == 9.0

    def boom(*_args, **_kwargs):
        raise httpx.ConnectError("connection refused")

    failed = module_tcp_service(endpoint, fetch=boom)
    assert failed["state"] == "failed"
    assert "refused" in (failed["detail"] or "")


def test_collect_services_appends_tcp_modules():
    def fetch_tcp(base_url, path, *, timeout):
        return {"state": "degraded", "uptime_s": 1, "checks": [{"name": "module.alive", "state": "degraded"}]}

    rows = collect_services(
        core_remote=False,
        logd_configured=False,
        module_endpoints=[ModuleEndpoint(id="reference", host="module-reference", port=9199)],
        fetch_tcp=fetch_tcp,
    )
    assert [row["id"] for row in rows] == ["core", "api", "logd", "reference"]
    assert rows[-1]["state"] == "degraded"
    assert services_attention(rows)
