"""Management HTTP for the Hub (#543) — health/metrics/manifest + HTTPS discovery.

Uses the stdlib ``ModuleHttpServer`` helper (no FastAPI). Real-time handset
signaling and WebRTC media belong in a separate WSS/WebRTC adapter later; they
must not run on this management port.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from .config import HubSettings
from .discovery import (
    HUB_DISCOVERY_WELL_KNOWN_PATH,
    build_discovery_document,
    discovery_http_permitted,
)
from .signaling_wss import load_wss_ssl_context

from contracts import (
    CONTRACT_VERSION,
    Emitter,
    Header,
    HealthCheck,
    HealthReport,
    HealthState,
    ListSink,
    Metrics,
    ModuleAnnounce,
    ModuleManifest,
    ModuleStatus,
    ResourceBudget,
    Severity,
    Source,
    is_compatible,
    new_id,
    utc_now,
)
from contracts.module_http import ModuleHttpServer
from contracts.versioning import parse_version

HUB_MODULE_ID = "arc-command-hub"
HUB_MODULE_VERSION = "0.0.1-scaffold"


def build_manifest(*, health_port: int) -> ModuleManifest:
    return ModuleManifest(
        id=HUB_MODULE_ID,
        version=HUB_MODULE_VERSION,
        contract_version=f"{CONTRACT_VERSION[0]}.{CONTRACT_VERSION[1]}",
        capabilities=[
            "arc.command.hub.lab",
            "observability.health",
            "handset.signaling.stub",
        ],
        devices=[],
        resources=ResourceBudget(memory_mb=256, cpu_millicores=250),
        health_port=health_port,
    )


class ManagementServer:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        hub_id: str,
        settings: HubSettings | None = None,
        signaling_bound_port: Callable[[], int | None] | None = None,
    ) -> None:
        self.hub_id = hub_id
        self._settings = settings
        self._signaling_bound_port = signaling_bound_port or (lambda: None)
        self._started_at = time.monotonic()
        self.metrics = Metrics()
        self.emitter = Emitter(
            module=HUB_MODULE_ID,
            version=HUB_MODULE_VERSION,
            sinks=[ListSink()],
            capacity=64,
            metrics=self.metrics,
        )
        self.manifest = build_manifest(health_port=port if port >= 1024 else 9280)
        self._http: Optional[ModuleHttpServer] = None
        self._host = host
        self._port = port
        self._using_tls = False

    def _management_ssl_context(self) -> object | None:
        if self._settings is None:
            return None
        cert = self._settings.management_tls_certfile
        key = self._settings.management_tls_keyfile
        if not cert or not key:
            return None
        return load_wss_ssl_context(certfile=cert, keyfile=key)

    def _discovery_get(self, path: str) -> tuple[int, str, bytes] | None:
        if path != HUB_DISCOVERY_WELL_KNOWN_PATH or self._settings is None:
            return None
        if not discovery_http_permitted(
            settings=self._settings,
            bind_host=self._host,
            using_tls=self._using_tls,
        ):
            return 404, "application/json", b'{"error":"not_found"}'
        try:
            doc = build_discovery_document(
                self._settings,
                bound_signaling_port=self._signaling_bound_port(),
            )
        except (ValueError, UnicodeError):
            return 404, "application/json", b'{"error":"not_found"}'
        if doc is None:
            return 404, "application/json", b'{"error":"not_found"}'
        body = doc.model_dump_json().encode("utf-8")
        return 200, "application/json", body

    def _header(self) -> Header:
        return Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=self.emitter.sequencer.boot_id,
            seq=self.emitter.sequencer.next(),
            source=Source(module=HUB_MODULE_ID, version=HUB_MODULE_VERSION),
        )

    def _works_with_core(self) -> bool:
        return is_compatible(parse_version(self.manifest.contract_version), CONTRACT_VERSION)

    def _health(self) -> HealthReport:
        uptime = max(0.0, time.monotonic() - self._started_at)
        checks = [
            HealthCheck(name="module.alive", state=HealthState.OK),
            HealthCheck(
                name="module.contract",
                state=HealthState.OK if self._works_with_core() else HealthState.FAILED,
            ),
            HealthCheck(
                name="handset.signaling.boundary",
                state=HealthState.OK,
            ),
        ]
        overall = HealthState.OK if all(c.state is HealthState.OK for c in checks) else HealthState.DEGRADED
        if any(c.state is HealthState.FAILED for c in checks):
            overall = HealthState.FAILED
        return HealthReport(header=self._header(), state=overall, uptime_s=uptime, checks=checks)

    def _announce(self) -> ModuleAnnounce:
        port = self.bound_port
        return ModuleAnnounce(
            header=self._header(),
            manifest=self.manifest.model_copy(update={"health_port": port}),
        )

    def _status(self) -> ModuleStatus:
        uptime = max(0.0, time.monotonic() - self._started_at)
        manifest = self.manifest
        return ModuleStatus(
            header=self._header(),
            module=manifest.id,
            version=manifest.version,
            contract_version=manifest.contract_version,
            capabilities=list(manifest.capabilities),
            uptime_s=uptime,
            health_port=self.bound_port,
        )

    def start(self) -> None:
        self.emitter.start()
        self.emitter.emit(Severity.INFO, "arc.command.hub.starting", hub_id=self.hub_id)
        ssl_ctx = self._management_ssl_context()
        self._using_tls = ssl_ctx is not None
        self._http = ModuleHttpServer(
            host=self._host,
            port=self._port,
            health=self._health,
            metrics=self.metrics,
            announce=self._announce,
            status=self._status,
            on_get=self._discovery_get,
            ssl_context=ssl_ctx,
        )
        self._http.start()

    def stop(self) -> None:
        if self._http is not None:
            self._http.stop()
        self.emitter.stop()

    @property
    def bound_port(self) -> int:
        if self._http is None:
            return self._port
        return self._http.bound_port