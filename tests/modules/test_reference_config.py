"""Stage 4 (#230): reference module config.snapshot over health HTTP."""
from __future__ import annotations

import pytest

from contracts import (
    ConfigApplied,
    ConfigResult,
    ConfigSnapshot,
    Header,
    Source,
    new_id,
    utc_now,
)
from modules.reference import ReferenceModule, build_manifest


def _get(url: str, timeout: float = 2.0) -> tuple[int, bytes]:
    import urllib.request

    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def _post(url: str, body: bytes, timeout: float = 2.0) -> tuple[int, bytes]:
    import urllib.request

    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


@pytest.fixture
def module():
    mod = ReferenceModule(host="127.0.0.1", port=0)
    mod.start()
    try:
        yield mod
    finally:
        mod.stop()


def _snapshot(module_id: str, version: int, values: dict) -> ConfigSnapshot:
    return ConfigSnapshot(
        header=Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            source=Source(module="tester", version="0.0.1"),
        ),
        module=module_id,
        config_version=version,
        values=values,
    )


def test_manifest_advertises_config_capability():
    manifest = build_manifest(health_port=9199)
    assert "config.snapshot" in manifest.capabilities


def test_get_config_returns_snapshot(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    status, body = _get(f"{base}/config")
    assert status == 200
    snap = ConfigSnapshot.model_validate_json(body)
    assert snap.module == "reference"
    assert snap.config_version == 1
    assert snap.values.get("lab_tag") == "stage4-reference"


def test_post_config_applies_new_version(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    payload = _snapshot("reference", 2, {"lab_tag": "lab-b"}).model_dump_json().encode()
    status, body = _post(f"{base}/config", payload)
    assert status == 200
    applied = ConfigApplied.model_validate_json(body)
    assert applied.result is ConfigResult.APPLIED
    assert applied.config_version == 2
    _, current = _get(f"{base}/config")
    snap = ConfigSnapshot.model_validate_json(current)
    assert snap.config_version == 2
    assert snap.values["lab_tag"] == "lab-b"


def test_post_rejects_secrets_in_values(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    snap = _snapshot("reference", 2, {"lab_tag": "ok"})
    # Bypass client-side validation: the module must reject secret-like keys in values.
    raw = snap.model_dump_json()
    import json

    body = json.loads(raw)
    body["values"]["api_token"] = "no"
    payload = json.dumps(body).encode()
    import urllib.error

    with pytest.raises(urllib.error.HTTPError) as error:
        _post(f"{base}/config", payload)
    assert error.value.code == 400


def test_post_rejects_wrong_module(module: ReferenceModule):
    base = f"http://127.0.0.1:{module.health_port}"
    payload = _snapshot("other-mod", 2, {"lab_tag": "x"}).model_dump_json().encode()
    status, body = _post(f"{base}/config", payload)
    assert status == 200
    applied = ConfigApplied.model_validate_json(body)
    assert applied.result is ConfigResult.REJECTED
    assert applied.error is not None
    assert applied.error.code == "config.wrong_module"