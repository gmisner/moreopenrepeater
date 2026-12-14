"""Fake supervised reference module for Stage 4 (#221 / #230).

This process owns no radio, audio or PTT. It declares a ModuleManifest, serves
`/health`, `/metrics` and `/manifest` on its health port, and accepts a local
`POST /speak` that applies the same stale / duplicate screening the core uses
(`screen_speak_request`) so reconnect and expiry behavior can be tested without
hardware.

Fault-injection env (tests and lab only):

- `MOREOPENREPEATER_REFERENCE_CRASH_AFTER_S` — exit after N seconds
- `MOREOPENREPEATER_REFERENCE_HANG_HEALTH=1` — never answer GET /health
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime
from typing import Mapping, Optional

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
    SpeakDecision,
    SpeakRequest,
    is_compatible,
    new_id,
    utc_now,
)
from contracts.module_config import ReferenceModuleConfigValues
from contracts.module_http import ModuleHttpServer
from contracts.module_registry_client import post_module_announce
from contracts.versioning import parse_version
from modules.config_http import ModuleConfigState
from modules.speak_http import ModuleSpeakState

_logger = logging.getLogger("moreopenrepeater.modules.reference")

MODULE_ID = "reference"
MODULE_VERSION = "0.1.0"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 9199


def build_manifest(*, health_port: int) -> ModuleManifest:
    return ModuleManifest(
        id=MODULE_ID,
        version=MODULE_VERSION,
        contract_version=f"{CONTRACT_VERSION[0]}.{CONTRACT_VERSION[1]}",
        capabilities=[
            "module.reference",
            "observability.health",
            "config.snapshot",
            "speak.request.lab",
        ],
        devices=[],
        resources=ResourceBudget(memory_mb=64, cpu_millicores=50),
        health_port=health_port,
    )


class ReferenceModule:
    """In-process reference module: health HTTP plus a local speak screener."""

    def __init__(
        self,
        *,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        hang_health: bool = False,
        crash_after_s: Optional[float] = None,
        registry_url: Optional[str] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.hang_health = hang_health
        self.crash_after_s = crash_after_s
        self.registry_url = (registry_url or "").strip() or None
        self.started_at = time.monotonic()
        self.metrics = Metrics()
        self.emitter = Emitter(
            module=MODULE_ID,
            version=MODULE_VERSION,
            sinks=[ListSink()],
            capacity=100,
            metrics=self.metrics,
        )
        self.sequencer = self.emitter.sequencer
        self.speak = ModuleSpeakState(
            module_id=MODULE_ID,
            module_version=MODULE_VERSION,
            boot_id=self.sequencer.boot_id,
            next_seq=self.sequencer.next,
        )
        self._config = ModuleConfigState(
            module_id=MODULE_ID,
            module_version=MODULE_VERSION,
            boot_id=self.sequencer.boot_id,
            next_seq=self.sequencer.next,
            values_model=ReferenceModuleConfigValues,
            defaults=ReferenceModuleConfigValues(),
            emitter=self.emitter,
        )
        self.manifest = build_manifest(health_port=port if port else DEFAULT_PORT)
        self._http: Optional[ModuleHttpServer] = None
        self._stop = threading.Event()
        self._crash_timer: Optional[threading.Timer] = None

    @property
    def boot_id(self) -> str:
        return self.sequencer.boot_id

    @property
    def health_port(self) -> int:
        if self._http is None:
            return self.port
        return self._http.bound_port

    def works_with_core(self, core: tuple[int, int] = CONTRACT_VERSION) -> bool:
        return is_compatible(parse_version(self.manifest.contract_version), core)

    def announce(self) -> ModuleAnnounce:
        return ModuleAnnounce(
            header=Header(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=self.boot_id,
                seq=self.sequencer.next(),
                source=Source(module=MODULE_ID, version=MODULE_VERSION),
            ),
            manifest=self.manifest.model_copy(update={"health_port": self.health_port}),
        )

    def health(self) -> HealthReport:
        uptime = max(0.0, time.monotonic() - self.started_at)
        checks = [
            HealthCheck(name="module.alive", state=HealthState.OK),
            HealthCheck(
                name="module.contract",
                state=HealthState.OK if self.works_with_core() else HealthState.FAILED,
            ),
        ]
        try:
            drops = self.metrics.counter_sum("mor_log_events_dropped_total")
        except ValueError:
            drops = 0.0
        emit_state = HealthState.DEGRADED if drops > 0 else HealthState.OK
        checks.append(HealthCheck(name="observability.emit", state=emit_state))
        if any(c.state is HealthState.FAILED for c in checks):
            overall = HealthState.FAILED
        elif any(c.state is HealthState.DEGRADED for c in checks):
            overall = HealthState.DEGRADED
        else:
            overall = HealthState.OK
        return HealthReport(
            header=Header(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=self.boot_id,
                seq=self.sequencer.next(),
                source=Source(module=MODULE_ID, version=MODULE_VERSION),
            ),
            state=overall,
            uptime_s=uptime,
            checks=checks,
        )

    def module_status(self) -> ModuleStatus:
        uptime = max(0.0, time.monotonic() - self.started_at)
        manifest = self.manifest
        return ModuleStatus(
            header=Header(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=self.boot_id,
                seq=self.sequencer.next(),
                source=Source(module=MODULE_ID, version=MODULE_VERSION),
            ),
            module=manifest.id,
            version=manifest.version,
            contract_version=manifest.contract_version,
            capabilities=list(manifest.capabilities),
            uptime_s=uptime,
            health_port=self.health_port,
        )

    def decide_speak(self, request: SpeakRequest, *, now: Optional[datetime] = None) -> SpeakDecision:
        """Apply core-equivalent stale / duplicate screening locally (no TX)."""
        return self.speak.decide(request, now=now)

    def _on_post(self, path: str, raw: bytes) -> tuple[int, str, bytes]:
        return self.speak.handle_post(path, raw)

    def start(self) -> None:
        self.emitter.start()
        self.emitter.emit(Severity.INFO, "module.starting")
        self._http = ModuleHttpServer(
            host=self.host,
            port=self.port,
            health=self.health,
            metrics=self.metrics,
            announce=self.announce,
            hang_health=lambda: self.hang_health,
            status=self.module_status,
            on_post=self._on_post,
            config_get=lambda: self._config.snapshot_json().encode("utf-8"),
            config_post=self._config.apply,
        )
        self._http.start()
        self.manifest = build_manifest(health_port=self.health_port)
        if self.crash_after_s is not None and self.crash_after_s >= 0:
            self._crash_timer = threading.Timer(self.crash_after_s, self._crash)
            self._crash_timer.daemon = True
            self._crash_timer.start()
        self.emitter.emit(Severity.INFO, "module.started", health_port=self.health_port)
        if self.registry_url:
            threading.Thread(
                target=self._announce_registry,
                name="module-registry-announce",
                daemon=True,
            ).start()

    def _announce_registry(self) -> None:
        if not self.registry_url:
            return
        ok = post_module_announce(self.registry_url, self.announce())
        event = "module.registry.announced" if ok else "module.registry.unreachable"
        severity = Severity.INFO if ok else Severity.WARNING
        self.emitter.emit(severity, event, url=self.registry_url)

    def stop(self) -> None:
        self._stop.set()
        if self._crash_timer is not None:
            self._crash_timer.cancel()
        if self._http is not None:
            self._http.stop()
            self._http = None
        self.emitter.emit(Severity.INFO, "module.stopped")
        self.emitter.stop()

    def _crash(self) -> None:
        _logger.error("reference module crash injection")
        os._exit(1)

    def run_forever(self) -> None:
        self.start()
        try:
            while not self._stop.wait(0.5):
                pass
        finally:
            self.stop()


def settings_from_env(env: Mapping[str, str]) -> dict:
    host = (env.get("MOREOPENREPEATER_REFERENCE_HOST") or DEFAULT_HOST).strip() or DEFAULT_HOST
    raw_port = (env.get("MOREOPENREPEATER_REFERENCE_PORT") or str(DEFAULT_PORT)).strip()
    try:
        port = int(raw_port)
    except ValueError:
        port = DEFAULT_PORT
    hang = (env.get("MOREOPENREPEATER_REFERENCE_HANG_HEALTH") or "").strip() in {"1", "true", "yes"}
    crash_raw = (env.get("MOREOPENREPEATER_REFERENCE_CRASH_AFTER_S") or "").strip()
    crash_after: Optional[float] = None
    if crash_raw:
        try:
            crash_after = float(crash_raw)
        except ValueError:
            crash_after = None
    registry_url = (env.get("MOREOPENREPEATER_MODULE_REGISTRY_URL") or "").strip() or None
    return {
        "host": host,
        "port": port,
        "hang_health": hang,
        "crash_after_s": crash_after,
        "registry_url": registry_url,
    }


def main(argv: Optional[list[str]] = None) -> int:
    del argv  # reserved for future flags
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    module = ReferenceModule(**settings_from_env(os.environ))

    def _stop(*_args: object) -> None:
        module._stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    module.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
