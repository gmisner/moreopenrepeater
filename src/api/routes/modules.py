"""Optional module lifecycle registry (#221 / #230)."""
from __future__ import annotations

from typing import Any, Optional, Sequence

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..module_registry import ModuleRegistry, shared_module_registry


class ModuleAnnounceAccepted(BaseModel):
    status: str = "registered"
    id: str
    boot_id: str


class ModuleRegistryRow(BaseModel):
    id: str
    version: str
    boot_id: str
    contract_version: str
    health_port: int
    capabilities: list[str] = Field(default_factory=list)
    announced_at: float


class ModuleRegistryResponse(BaseModel):
    modules: list[ModuleRegistryRow] = Field(default_factory=list)
    device_conflicts: list[str] = Field(default_factory=list)


def register(
    app: FastAPI,
    *,
    registry: Optional[ModuleRegistry] = None,
    auth_dependencies: Sequence,
) -> None:
    reg = registry or shared_module_registry()

    @app.post("/api/modules/announce", response_model=ModuleAnnounceAccepted)
    async def post_module_announce(body: dict[str, Any]) -> dict[str, str]:
        """Lifecycle announce from an optional module (no session auth; internal network only)."""
        try:
            row = reg.register(body)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {"status": "registered", "id": row.id, "boot_id": row.boot_id}

    @app.get("/api/modules", response_model=ModuleRegistryResponse, dependencies=auth_dependencies)
    async def get_registered_modules() -> dict[str, Any]:
        return reg.snapshot()
