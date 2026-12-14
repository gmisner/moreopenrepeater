"""Apply ``ConfigSnapshot`` on a module's health HTTP port (#221 / #230).

Shared by the reference module and future extractions. Never touches radio,
audio or PTT.
"""
from __future__ import annotations

from typing import Any, Callable, Optional, Type

from pydantic import BaseModel, ValidationError

from contracts import (
    ConfigApplied,
    ConfigResult,
    ConfigSnapshot,
    Header,
    Severity,
    Source,
    StructuredError,
    new_id,
    utc_now,
)
from contracts import Emitter


class ModuleConfigState:
    """Versioned config held in memory inside a module process."""

    def __init__(
        self,
        *,
        module_id: str,
        module_version: str,
        boot_id: str,
        next_seq: Callable[[], int],
        values_model: Type[BaseModel],
        defaults: BaseModel,
        emitter: Optional[Emitter] = None,
        on_applied: Callable[[BaseModel], None] | None = None,
    ) -> None:
        self._module_id = module_id
        self._module_version = module_version
        self._boot_id = boot_id
        self._next_seq = next_seq
        self._values_model = values_model
        self._values: BaseModel = defaults
        self._config_version = 1
        self._emitter = emitter
        self._on_applied = on_applied

    @property
    def config_version(self) -> int:
        return self._config_version

    def snapshot_json(self) -> str:
        body = ConfigSnapshot(
            header=Header(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=self._boot_id,
                seq=self._next_seq(),
                source=Source(module=self._module_id, version=self._module_version),
            ),
            module=self._module_id,
            config_version=self._config_version,
            values=self._values.model_dump(),
        )
        return body.model_dump_json()

    def apply(self, raw: bytes) -> tuple[int, str, bytes]:
        try:
            snapshot = ConfigSnapshot.model_validate_json(raw)
        except ValidationError:
            err = StructuredError(code="request.invalid", message="Config snapshot was rejected.")
            return 400, "application/json", err.model_dump_json().encode()
        applied = self._apply_snapshot(snapshot)
        return 200, "application/json", applied.model_dump_json().encode()

    def _apply_snapshot(self, snapshot: ConfigSnapshot) -> ConfigApplied:
        header = Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=self._boot_id,
            seq=self._next_seq(),
            source=Source(module=self._module_id, version=self._module_version),
            request_id=snapshot.header.message_id,
        )
        if snapshot.module != self._module_id:
            return ConfigApplied(
                header=header,
                config_version=self._config_version,
                result=ConfigResult.REJECTED,
                error=StructuredError(code="config.wrong_module", message="This snapshot is for another module."),
            )
        if snapshot.config_version < self._config_version:
            return ConfigApplied(
                header=header,
                config_version=self._config_version,
                result=ConfigResult.REJECTED,
                error=StructuredError(code="config.stale", message="A newer config version is already applied."),
            )
        if snapshot.config_version == self._config_version:
            return ConfigApplied(header=header, config_version=self._config_version, result=ConfigResult.APPLIED)
        try:
            parsed = self._values_model.model_validate(snapshot.values)
        except ValidationError as error:
            return ConfigApplied(
                header=header,
                config_version=self._config_version,
                result=ConfigResult.REJECTED,
                error=StructuredError(code="config.invalid", message=str(error)),
            )
        self._values = parsed
        self._config_version = snapshot.config_version
        if self._on_applied is not None:
            self._on_applied(parsed)
        if self._emitter is not None:
            self._emitter.emit(Severity.INFO, "config.applied", config_version=self._config_version)
        return ConfigApplied(header=header, config_version=self._config_version, result=ConfigResult.APPLIED)

    def values_dict(self) -> dict[str, Any]:
        return self._values.model_dump()