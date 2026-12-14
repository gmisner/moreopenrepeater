"""In-memory optional-module registry owned by the API (#221 / #230).

Modules push ``ModuleAnnounce`` over HTTP at startup (and after restart).
The controller never imports this module. Registry loss or a bad announce
does not affect local repeating.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from contracts.manifest import ModuleAnnounce, ModuleManifest, find_device_conflicts
from pydantic import ValidationError


@dataclass(frozen=True)
class RegisteredModule:
    """One module's latest successful announce."""

    id: str
    version: str
    boot_id: str
    contract_version: str
    health_port: int
    capabilities: tuple[str, ...]
    announced_at: float  # wall seconds
    manifest: ModuleManifest

    def to_row(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "boot_id": self.boot_id,
            "contract_version": self.contract_version,
            "health_port": self.health_port,
            "capabilities": list(self.capabilities),
            "announced_at": self.announced_at,
        }


class ModuleRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._modules: dict[str, RegisteredModule] = {}

    def clear(self) -> None:
        with self._lock:
            self._modules.clear()

    def register(self, payload: Mapping[str, Any]) -> RegisteredModule:
        try:
            announce = ModuleAnnounce.model_validate(payload)
        except ValidationError as error:
            raise ValueError(str(error)) from error
        manifest = announce.manifest
        row = RegisteredModule(
            id=manifest.id,
            version=manifest.version,
            boot_id=announce.header.boot_id,
            contract_version=manifest.contract_version,
            health_port=manifest.health_port,
            capabilities=tuple(manifest.capabilities),
            announced_at=time.time(),
            manifest=manifest,
        )
        with self._lock:
            self._modules[manifest.id] = row
        return row

    def list_modules(self) -> list[RegisteredModule]:
        with self._lock:
            return sorted(self._modules.values(), key=lambda item: item.id)

    def device_conflicts(self) -> list[str]:
        manifests = [item.manifest for item in self.list_modules()]
        return find_device_conflicts(manifests)

    def snapshot(self) -> dict[str, Any]:
        modules = self.list_modules()
        return {
            "modules": [item.to_row() for item in modules],
            "device_conflicts": find_device_conflicts([item.manifest for item in modules]),
        }


_REGISTRY = ModuleRegistry()


def shared_module_registry() -> ModuleRegistry:
    return _REGISTRY