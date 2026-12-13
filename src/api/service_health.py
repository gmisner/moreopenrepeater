"""Contracted service health for the Alerts & health ops page (#221).

Reads each module's own `/health` over the sockets it already exposes (core,
logd) and, when configured, over TCP health ports for optional modules
(Stage 4 / #230). Never talks to Docker. The response is shaped after
`contracts.HealthReport` so the dashboard can trust the summary without
importing the draft contracts package into the API process.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Optional, Sequence

import httpx

from .time_sync import STATUS_FRESH_SECONDS

HealthState = Literal["ok", "degraded", "failed", "starting", "unavailable"]
CHECK_STATES = frozenset({"ok", "degraded", "failed"})
REPORT_STATES = frozenset({"ok", "degraded", "failed", "starting"})

CORE_TIMEOUT_SECONDS = 2.0
LOGD_TIMEOUT_SECONDS = 2.0
MODULE_TIMEOUT_SECONDS = 2.0

#: `MOREOPENREPEATER_MODULE_HEALTH=reference@module-reference:9199,other@host:9200`
MODULE_HEALTH_ENV = "MOREOPENREPEATER_MODULE_HEALTH"
_MODULE_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_MODULE_HOST = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class ModuleEndpoint:
    """One optional module the API should poll for `/health` over TCP."""

    id: str
    host: str
    port: int

    @property
    def label(self) -> str:
        if self.id == "reference":
            return "Reference module"
        return self.id.replace("-", " ").replace("_", " ").title()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"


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


def fetch_tcp_json(base_url: str, path: str, *, timeout: float) -> Any:
    """GET JSON from a module's TCP health port. Bounded; never used on the radio path."""
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout) as client:
        response = client.get(path)
    try:
        body = response.json()
    except ValueError as error:
        raise OSError("the answer was not JSON") from error
    if response.status_code != 200:
        raise OSError(f"answered HTTP {response.status_code}")
    return body


def parse_module_health_env(raw: str) -> list[ModuleEndpoint]:
    """Parse ``id@host:port`` entries. Bad entries are skipped (logged by the caller if needed)."""
    endpoints: list[ModuleEndpoint] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        if "@" not in item or ":" not in item.rsplit("@", 1)[-1]:
            continue
        module_id, address = item.split("@", 1)
        module_id = module_id.strip()
        host, _, port_text = address.strip().rpartition(":")
        host = host.strip()
        if not _MODULE_ID.match(module_id) or not host or not _MODULE_HOST.match(host):
            continue
        try:
            port = int(port_text)
        except ValueError:
            continue
        if not (1024 <= port <= 65535) or module_id in seen:
            continue
        seen.add(module_id)
        endpoints.append(ModuleEndpoint(id=module_id, host=host, port=port))
    return endpoints


def module_tcp_service(
    endpoint: ModuleEndpoint,
    *,
    fetch: Callable[..., Any] = fetch_tcp_json,
) -> dict[str, Any]:
    """Optional module over TCP. Unreachable → failed; omitted only when not configured."""
    try:
        body = fetch(endpoint.base_url, "/health", timeout=MODULE_TIMEOUT_SECONDS)
    except (OSError, httpx.HTTPError) as error:
        return _service(
            id=endpoint.id,
            label=endpoint.label,
            state="failed",
            detail=str(error) or "the module did not answer",
        )
    return parse_health_report(body, id=endpoint.id, label=endpoint.label)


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


def time_service(
    container: Mapping[str, Any],
    *,
    status_file_exists: bool,
    now: Optional[float] = None,
) -> Optional[dict[str, Any]]:
    """Optional chrony time container.

    Omitted when there is no live status (a leftover `status.json` after the time
    profile was turned off must not look like a failure). Shown as failed only
    when the supervisor has written recently and chronyd is down.
    """
    if not status_file_exists:
        return None
    updated_at = container.get("updated_at")
    wall = time.time() if now is None else now
    fresh = isinstance(updated_at, (int, float)) and not isinstance(updated_at, bool) and abs(wall - float(updated_at)) <= STATUS_FRESH_SECONDS
    if not fresh:
        return None
    config_error = container.get("config_error")
    if isinstance(config_error, str) and config_error:
        return _service(
            id="time",
            label="Time",
            state="failed",
            checks=[_check("time.config", "failed", config_error)],
            detail=config_error,
        )
    if not container.get("running"):
        return _service(
            id="time",
            label="Time",
            state="failed",
            checks=[_check("time.chronyd", "failed", "not running")],
            detail="the time container is not running",
        )
    if container.get("synced") is False:
        offset = container.get("offset_ms")
        detail = f"clock offset {offset:.0f} ms" if isinstance(offset, (int, float)) else "clock not synced"
        return _service(
            id="time",
            label="Time",
            state="degraded",
            checks=[_check("time.sync", "degraded", detail)],
            detail=detail,
        )
    return _service(
        id="time",
        label="Time",
        state="ok",
        checks=[_check("time.chronyd", "ok")],
        detail="Healthy",
    )


def winlink_service(status: Optional[Mapping[str, Any]], *, present: bool) -> Optional[dict[str, Any]]:
    """Optional Winlink gateway. Omitted when the profile is off and nothing has answered."""
    if status is None:
        return None
    enabled = bool(status.get("enabled"))
    if not present and not enabled:
        return None
    checks_raw = status.get("checks") if isinstance(status.get("checks"), list) else []
    checks: list[dict[str, Any]] = []
    for item in checks_raw[:50]:
        if not isinstance(item, Mapping):
            continue
        name = item.get("id")
        if not isinstance(name, str):
            continue
        ok = bool(item.get("ok"))
        reason = item.get("reason")
        checks.append(
            _check(
                f"winlink.{name}",
                "ok" if ok else "failed",
                reason if isinstance(reason, str) else None,
            )
        )
    if enabled and all(c["state"] == "ok" for c in checks):
        return _service(id="winlink", label="Winlink", state="ok", checks=checks, detail="Healthy")
    if enabled:
        problems = status.get("problems")
        detail = problems[0] if isinstance(problems, list) and problems and isinstance(problems[0], str) else "one or more probes failed"
        return _service(id="winlink", label="Winlink", state="degraded", checks=checks, detail=detail)
    return _service(
        id="winlink",
        label="Winlink",
        state="failed",
        checks=checks or [_check("winlink.gateway", "failed", "not answering")],
        detail="the gateway is not answering",
    )


def allstar_service(status: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """Optional AllStar node. Omitted when the Asterisk config volume is not available."""
    if status is None or not status.get("available"):
        return None
    error = status.get("error")
    audio = status.get("audio") if isinstance(status.get("audio"), Mapping) else {}
    if isinstance(error, str) and error:
        return _service(
            id="allstar",
            label="AllStar",
            state="failed",
            checks=[_check("allstar.config", "failed", error)],
            detail=error,
        )
    audio_error = audio.get("error")
    if isinstance(audio_error, str) and audio_error:
        return _service(
            id="allstar",
            label="AllStar",
            state="failed",
            checks=[_check("allstar.audio", "failed", audio_error)],
            detail=audio_error,
        )
    if audio.get("configured") and not audio.get("running"):
        return _service(
            id="allstar",
            label="AllStar",
            state="degraded",
            checks=[_check("allstar.audio", "degraded", "audio link not running")],
            detail="audio link not running",
        )
    return _service(
        id="allstar",
        label="AllStar",
        state="ok",
        checks=[_check("allstar.node", "ok")],
        detail="Healthy",
    )


def services_attention(services: Sequence[Mapping[str, Any]]) -> bool:
    """True when the dashboard should show a Services degraded badge."""
    return any(row.get("state") in {"degraded", "failed"} for row in services)


def collect_services(
    *,
    core_remote: bool = False,
    core_socket: Optional[Path] = None,
    logd_configured: bool = False,
    logd_socket: Optional[Path] = None,
    time_container: Optional[Mapping[str, Any]] = None,
    time_status_file_exists: bool = False,
    time_now: Optional[float] = None,
    winlink_status: Optional[Mapping[str, Any]] = None,
    winlink_present: bool = False,
    allstar_status: Optional[Mapping[str, Any]] = None,
    module_endpoints: Sequence[ModuleEndpoint] = (),
    fetch: Callable[..., Any] = fetch_unix_json,
    fetch_tcp: Callable[..., Any] = fetch_tcp_json,
) -> list[dict[str, Any]]:
    """Ordered services for the ops view. Optional modules are omitted when not set up."""
    rows = [
        core_service(remote=core_remote, socket_path=core_socket, fetch=fetch),
        api_service(),
        logd_service(configured=logd_configured, socket_path=logd_socket, fetch=fetch),
    ]
    time_row = time_service(time_container or {}, status_file_exists=time_status_file_exists, now=time_now)
    if time_row is not None:
        rows.append(time_row)
    allstar_row = allstar_service(allstar_status)
    if allstar_row is not None:
        rows.append(allstar_row)
    winlink_row = winlink_service(winlink_status, present=winlink_present)
    if winlink_row is not None:
        rows.append(winlink_row)
    for endpoint in module_endpoints:
        rows.append(module_tcp_service(endpoint, fetch=fetch_tcp))
    return rows
