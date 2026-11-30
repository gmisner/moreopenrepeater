"""Contracted service health for the Alerts & health ops page (#221).

Reads each module's own `/health` over the sockets it already exposes (core,
logd). Never talks to Docker. The response is shaped after
`contracts.HealthReport` so the dashboard can trust the summary without
importing the draft contracts package into the API process.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Optional, Sequence

import httpx

HealthState = Literal["ok", "degraded", "failed", "starting", "unavailable"]
CHECK_STATES = frozenset({"ok", "degraded", "failed"})
REPORT_STATES = frozenset({"ok", "degraded", "failed", "starting"})

CORE_TIMEOUT_SECONDS = 2.0
LOGD_TIMEOUT_SECONDS = 2.0


def _check(name: str, state: str, detail: Optional[str] = None) -> dict[str, Any]:
    return {"name": name, "state": state, "detail": detail}


def _service(
    *,
    id: str,
    label: str,
    state: HealthState,
    uptime_s: Optional[float] = None,
    checks: Optional[Sequence[Mapping[str, Any]]] = None,
    detail: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "id": id,
        "label": label,
        "state": state,
        "uptime_s": uptime_s,
        "checks": list(checks or ()),
        "detail": detail,
    }


def _normalize_checks(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw[:50]:
        if not isinstance(item, Mapping):
            continue
        name = item.get("name")
        state = item.get("state")
        if not isinstance(name, str) or state not in CHECK_STATES:
            continue
        error = item.get("error")
        detail = None
        if isinstance(error, Mapping):
            message = error.get("message")
            detail = message if isinstance(message, str) else None
        elif isinstance(error, str):
            detail = error
        out.append(_check(name[:60], state, detail))
    return out


def parse_health_report(body: Any, *, id: str, label: str) -> dict[str, Any]:
    """Turn a module's `/health` JSON into a services-row dict. Tolerates partial answers."""
    if not isinstance(body, Mapping):
        return _service(id=id, label=label, state="failed", detail="the answer was not a health report")
    state = body.get("state")
    if state not in REPORT_STATES:
        return _service(id=id, label=label, state="failed", detail="the answer was not a health report")
    uptime = body.get("uptime_s")
    uptime_s = float(uptime) if isinstance(uptime, (int, float)) and not isinstance(uptime, bool) and uptime >= 0 else None
    return _service(
        id=id,
        label=label,
        state=state,
        uptime_s=uptime_s,
        checks=_normalize_checks(body.get("checks")),
    )


def fetch_unix_json(socket_path: Path, path: str, *, host: str, timeout: float) -> Any:
    transport = httpx.HTTPTransport(uds=str(socket_path), verify=False)
    with httpx.Client(transport=transport, base_url=f"http://{host}", timeout=timeout) as client:
        response = client.get(path)
    try:
        body = response.json()
    except ValueError as error:
        raise OSError("the answer was not JSON") from error
    if response.status_code != 200:
        raise OSError(f"answered HTTP {response.status_code}")
    return body


def core_service(
    *,
    remote: bool,
    socket_path: Optional[Path],
    fetch: Callable[..., Any] = fetch_unix_json,
) -> dict[str, Any]:
    """Controller health. Remote installs ask the core socket; native runs report local."""
    if not remote:
        return _service(
            id="core",
            label="Controller",
            state="ok",
            checks=[_check("core.process", "ok")],
            detail="runs in this process",
        )
    if socket_path is None:
        return _service(id="core", label="Controller", state="unavailable", detail="the controller socket is not set")
    try:
        body = fetch(socket_path, "/health", host="core", timeout=CORE_TIMEOUT_SECONDS)
    except (OSError, httpx.HTTPError) as error:
        return _service(id="core", label="Controller", state="failed", detail=str(error) or "the controller did not answer")
    return parse_health_report(body, id="core", label="Controller")


def logd_service(
    *,
    configured: bool,
    socket_path: Optional[Path],
    fetch: Callable[..., Any] = fetch_unix_json,
) -> dict[str, Any]:
    """Log collector. logd's `/health` is a short `{state, queue}`; normalize to the report shape."""
    if not configured or socket_path is None:
        return _service(
            id="logd",
            label="Log collector",
            state="unavailable",
            detail="not set up on this install",
        )
    try:
        body = fetch(socket_path, "/health", host="logd", timeout=LOGD_TIMEOUT_SECONDS)
    except (OSError, httpx.HTTPError) as error:
        return _service(
            id="logd",
            label="Log collector",
            state="failed",
            detail=str(error) or "the log collector did not answer",
        )
    if isinstance(body, Mapping) and body.get("state") in REPORT_STATES and "checks" in body:
        return parse_health_report(body, id="logd", label="Log collector")
    if not isinstance(body, Mapping) or body.get("state") not in {"ok", "degraded", "failed", "starting"}:
        return _service(id="logd", label="Log collector", state="failed", detail="the answer was not a health report")
    state = body["state"]
    queue = body.get("queue")
    detail = None
    checks = [_check("logd.collector", "ok" if state == "ok" else "degraded" if state == "degraded" else "failed")]
    if state == "degraded":
        detail = "losing events or the write path is failing"
        if isinstance(queue, int):
            checks = [_check("logd.queue", "degraded", f"queue depth {queue}")]
    return _service(id="logd", label="Log collector", state=state, checks=checks, detail=detail)


def api_service() -> dict[str, Any]:
    """This process is answering, so the dashboard API is up."""
    return _service(
        id="api",
        label="Dashboard",
        state="ok",
        checks=[_check("api.process", "ok")],
    )


def collect_services(
    *,
    core_remote: bool = False,
    core_socket: Optional[Path] = None,
    logd_configured: bool = False,
    logd_socket: Optional[Path] = None,
    fetch: Callable[..., Any] = fetch_unix_json,
) -> list[dict[str, Any]]:
    """Ordered services for the ops view: controller, dashboard, log collector."""
    return [
        core_service(remote=core_remote, socket_path=core_socket, fetch=fetch),
        api_service(),
        logd_service(configured=logd_configured, socket_path=logd_socket, fetch=fetch),
    ]
