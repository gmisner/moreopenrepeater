"""Stage 4 (#230): fake reference module — health, lifecycle, budgets, speak screening."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

import pytest

from contracts import (
    CONTRACT_VERSION,
    Header,
    HealthReport,
    HealthState,
    ModuleAnnounce,
    ModuleStatus,
    Priority,
    Severity,
    Source,
    SpeakDecision,
    SpeakRequest,
    SpeakStatus,
    new_id,
    utc_now,
)
from modules.reference import ReferenceModule, build_manifest

ROOT = Path(__file__).resolve().parents[2]


def _get(url: str, timeout: float = 2.0) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def _post(url: str, body: bytes, timeout: float = 2.0) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


def _speak(text: str = "test", *, expired: bool = False, key: str | None = None) -> SpeakRequest:
    now = utc_now()
    deadline = now - timedelta(seconds=1) if expired else now + timedelta(minutes=5)
    emitted = now - timedelta(seconds=2) if expired else now
    return SpeakRequest(
        header=Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=emitted,
            boot_id=new_id(),
            seq=0,
            source=Source(module="tester", version="0.0.1"),
        ),
        idempotency_key=key or f"key-{new_id()}",
        topic="module.reference",
        priority=Priority.NORMAL,
        deadline=deadline,
        text=text,
    )


@pytest.fixture
def module():
    mod = ReferenceModule(host="127.0.0.1", port=0)
    mod.start()
    try:
        yield mod
    finally:
        mod.stop()


def test_manifest_declares_resource_budget_and_compatible_contract():
    manifest = build_manifest(health_port=9199)
    assert manifest.resources.memory_mb == 64
    assert manifest.resources.cpu_millicores == 50
    assert "speak.request.lab" in manifest.capabilities
    assert manifest.works_with_core(CONTRACT_VERSION)
    assert not manifest.works_with_core((CONTRACT_VERSION[0] + 1, 0))


def test_health_metrics_and_manifest_endpoints(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    status, body = _get(f"{base}/health")
    assert status == 200
    report = HealthReport.model_validate_json(body)
    assert report.state is HealthState.OK
    assert report.header.source.module == "reference"
    assert report.header.boot_id == module.boot_id

    status, metrics = _get(f"{base}/metrics")
    assert status == 200
    text = metrics.decode()
    assert "mor_log_events_emitted_total" in text

    status, announce_body = _get(f"{base}/manifest")
    assert status == 200
    announce = ModuleAnnounce.model_validate_json(announce_body)
    assert announce.manifest.id == "reference"
    assert announce.manifest.health_port == module.health_port
    assert announce.manifest.resources.memory_mb == 64
    assert "speak.request.lab" in announce.manifest.capabilities

    status, status_body = _get(f"{base}/status")
    assert status == 200
    heartbeat = ModuleStatus.model_validate_json(status_body)
    assert heartbeat.module == "reference"
    assert heartbeat.header.boot_id == module.boot_id
    assert "speak.request.lab" in heartbeat.capabilities
    assert heartbeat.health_port == module.health_port


def test_health_reports_degraded_after_emit_drops(module: ReferenceModule):
    for i in range(250):
        module.emitter.emit(Severity.INFO, "module.flood", n=i)
    report = module.health()
    assert report.state is HealthState.DEGRADED
    assert any(c.name == "observability.emit" and c.state is HealthState.DEGRADED for c in report.checks)


def test_stale_and_duplicate_speak_are_rejected(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    first = _speak(key="same-key-12345678")
    status, body = _post(f"{base}/speak", first.model_dump_json().encode())
    assert status == 200
    assert SpeakDecision.model_validate_json(body).status is SpeakStatus.ACCEPTED

    dup = _speak(key="same-key-12345678")
    status, body = _post(f"{base}/speak", dup.model_dump_json().encode())
    assert SpeakDecision.model_validate_json(body).status is SpeakStatus.DUPLICATE

    expired = _speak(expired=True)
    status, body = _post(f"{base}/speak", expired.model_dump_json().encode())
    assert SpeakDecision.model_validate_json(body).status is SpeakStatus.EXPIRED


def test_queue_flood_counts_drops(module: ReferenceModule):
    # Fill past capacity with INFO; drops are counted on the metrics registry.
    for i in range(250):
        module.emitter.emit(Severity.INFO, "module.flood", n=i)
    module.emitter.drain_once()
    rendered = module.metrics.render()
    assert "mor_log_events_dropped_total" in rendered
    assert 'reason="queue_full"' in rendered


def test_hang_health_times_out():
    mod = ReferenceModule(host="127.0.0.1", port=0, hang_health=True)
    mod.start()
    try:
        with pytest.raises((TimeoutError, urllib.error.URLError)):
            _get(f"http://127.0.0.1:{mod.health_port}/health", timeout=0.3)
        # Metrics still answer on a different connection path once hang releases —
        # hang blocks only the /health handler thread; metrics should still work.
        status, _ = _get(f"http://127.0.0.1:{mod.health_port}/metrics", timeout=2.0)
        assert status == 200
    finally:
        mod.hang_health = False
        mod.stop()


def test_crash_and_restart_gets_new_boot_id():
    """Supervise a short-lived process: crash, restart, reconnect with new boot_id."""
    first = ReferenceModule(host="127.0.0.1", port=0)
    first.start()
    boot_a = first.boot_id
    status, body = _get(f"http://127.0.0.1:{first.health_port}/health")
    assert HealthReport.model_validate_json(body).header.boot_id == boot_a
    first.stop()

    second = ReferenceModule(host="127.0.0.1", port=0)
    second.start()
    try:
        boot_b = second.boot_id
        assert boot_b != boot_a
        status, body = _get(f"http://127.0.0.1:{second.health_port}/health")
        assert HealthReport.model_validate_json(body).header.boot_id == boot_b
        # After reconnect, a previously accepted key is not remembered (new ledger).
        req = _speak(key="reconnect-key-aaaa")
        # Accept on second instance even if first had accepted the same key earlier.
        decision = second.decide_speak(req)
        assert decision.status is SpeakStatus.ACCEPTED
    finally:
        second.stop()


def test_lifecycle_announce_to_registry_on_start(monkeypatch):
    posted: list[tuple[str, ModuleAnnounce]] = []

    def capture(url, announce, **kwargs):
        posted.append((url, announce))
        return True

    monkeypatch.setattr("modules.reference.post_module_announce", capture)
    mod = ReferenceModule(host="127.0.0.1", port=0, registry_url="http://api.test/announce")
    mod.start()
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not posted:
            time.sleep(0.05)
        assert len(posted) == 1
        url, announce = posted[0]
        assert url == "http://api.test/announce"
        assert announce.manifest.id == "reference"
        assert announce.header.boot_id == mod.boot_id
    finally:
        mod.stop()


def test_unreachable_registry_does_not_block_health(monkeypatch):
    monkeypatch.setattr("modules.reference.post_module_announce", lambda *args, **kwargs: False)
    mod = ReferenceModule(host="127.0.0.1", port=0, registry_url="http://127.0.0.1:1/announce")
    mod.start()
    try:
        status, _ = _get(f"http://127.0.0.1:{mod.health_port}/health")
        assert status == 200
    finally:
        mod.stop()


def test_subprocess_crash_injection_exits_nonzero():
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "MOREOPENREPEATER_REFERENCE_HOST": "127.0.0.1",
        "MOREOPENREPEATER_REFERENCE_PORT": "19200",
        "MOREOPENREPEATER_REFERENCE_CRASH_AFTER_S": "0.2",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "modules.reference"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        code = proc.wait(timeout=5)
        assert code != 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
