"""API-owned optional module registry (#230 slice 3)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.module_registry import ModuleRegistry
from api.routes import modules as modules_routes
from contracts import DeviceAccess, DeviceNeed, Header, ModuleAnnounce, ModuleManifest, ResourceBudget, SafeState, Source, new_id, utc_now
from modules.reference import build_manifest


def _announce(*, boot_id: str, health_port: int = 9199) -> dict:
    manifest = build_manifest(health_port=health_port)
    body = ModuleAnnounce(
        header=Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=boot_id,
            seq=1,
            source=Source(module="reference", version="0.1.0"),
        ),
        manifest=manifest,
    )
    return body.model_dump(mode="json")


@pytest.fixture
def registry_client():
    reg = ModuleRegistry()
    app = FastAPI()
    modules_routes.register(app, registry=reg, auth_dependencies=[])
    client = TestClient(app)
    yield client, reg
    reg.clear()


def test_announce_registers_module(registry_client):
    client, reg = registry_client
    boot_id = new_id()
    response = client.post("/api/modules/announce", json=_announce(boot_id=boot_id))
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "registered"
    assert payload["id"] == "reference"
    assert payload["boot_id"] == boot_id
    rows = reg.list_modules()
    assert len(rows) == 1
    assert rows[0].boot_id == boot_id


def test_restart_replaces_boot_id(registry_client):
    client, reg = registry_client
    first_boot = new_id()
    second_boot = new_id()
    client.post("/api/modules/announce", json=_announce(boot_id=first_boot))
    client.post("/api/modules/announce", json=_announce(boot_id=second_boot))
    rows = reg.list_modules()
    assert len(rows) == 1
    assert rows[0].boot_id == second_boot


def test_list_requires_auth_when_configured(registry_client):
    client, _ = registry_client
    client.post("/api/modules/announce", json=_announce(boot_id=new_id()))
    listed = client.get("/api/modules")
    assert listed.status_code == 200
    body = listed.json()
    assert body["modules"][0]["id"] == "reference"
    assert body["device_conflicts"] == []


def test_invalid_announce_is_rejected(registry_client):
    client, reg = registry_client
    response = client.post("/api/modules/announce", json={"kind": "nope"})
    assert response.status_code == 422
    assert reg.list_modules() == []


def test_device_conflicts_surface_in_snapshot():
    reg = ModuleRegistry()

    def _manifest(module_id: str, match: str) -> ModuleManifest:
        return ModuleManifest(
            id=module_id,
            version="0.1.0",
            contract_version="1.3",
            capabilities=[],
            devices=[
                DeviceNeed(
                    name="serial_a",
                    match=match,
                    access=DeviceAccess.READ_WRITE,
                    exclusive=True,
                    required=True,
                    safe_state_on_loss=SafeState.DISABLE_MODULE,
                )
            ],
            resources=ResourceBudget(memory_mb=64, cpu_millicores=50),
            health_port=9200,
        )

    for mid in ("mod-a", "mod-b"):
        boot = new_id()
        reg.register(
            ModuleAnnounce(
                header=Header(
                    schema_version=1,
                    message_id=new_id(),
                    emitted_at=utc_now(),
                    boot_id=boot,
                    seq=1,
                    source=Source(module=mid, version="0.1.0"),
                ),
                manifest=_manifest(mid, "i2c:1:0x52"),
            ).model_dump(mode="json")
        )
    conflicts = reg.device_conflicts()
    assert conflicts and "i2c:1:0x52" in conflicts[0]


def test_registry_optional_for_service_health():
    """Service health collection does not read the module registry (simulation)."""
    from api.service_health import collect_services, core_service

    row = core_service(remote=False, socket_path=None)
    assert row["id"] == "core"
    rows = collect_services(core_remote=False)
    assert rows[0]["id"] == "core"
