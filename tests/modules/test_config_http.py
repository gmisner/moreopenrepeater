"""Unit tests for modules.config_http.ModuleConfigState."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from contracts import (
    ConfigApplied,
    ConfigResult,
    ConfigSnapshot,
    Header,
    Source,
    new_id,
    utc_now,
)
from modules.config_http import ModuleConfigState


class _TinyValues(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    n: int = Field(default=1, ge=0, le=9)


def _snapshot(*, module: str = "reference", version: int = 2, values: dict | None = None) -> ConfigSnapshot:
    return ConfigSnapshot(
        header=Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id="boot-12345678",
            seq=1,
            source=Source(module="tester", version="0.0.1"),
        ),
        module=module,
        config_version=version,
        values=values or {"n": 2},
    )


def test_apply_bumps_version_and_values():
    state = ModuleConfigState(
        module_id="reference",
        module_version="0.1.0",
        boot_id="boot-12345678",
        next_seq=lambda: 1,
        values_model=_TinyValues,
        defaults=_TinyValues(),
    )
    status, _, body = state.apply(_snapshot(version=2).model_dump_json().encode())
    assert status == 200
    applied = ConfigApplied.model_validate_json(body)
    assert applied.result is ConfigResult.APPLIED
    assert applied.config_version == 2
    assert state.values_dict() == {"n": 2}


def test_stale_version_is_rejected():
    state = ModuleConfigState(
        module_id="reference",
        module_version="0.1.0",
        boot_id="boot-12345678",
        next_seq=lambda: 1,
        values_model=_TinyValues,
        defaults=_TinyValues(n=5),
    )
    state._config_version = 3  # noqa: SLF001 - test hook
    _, _, body = state.apply(_snapshot(version=2).model_dump_json().encode())
    applied = ConfigApplied.model_validate_json(body)
    assert applied.result is ConfigResult.REJECTED
    assert applied.error is not None
    assert applied.error.code == "config.stale"


def test_same_version_is_idempotent():
    state = ModuleConfigState(
        module_id="reference",
        module_version="0.1.0",
        boot_id="boot-12345678",
        next_seq=lambda: 1,
        values_model=_TinyValues,
        defaults=_TinyValues(),
    )
    _, _, body = state.apply(_snapshot(version=1, values={"n": 1}).model_dump_json().encode())
    applied = ConfigApplied.model_validate_json(body)
    assert applied.result is ConfigResult.APPLIED
    assert applied.config_version == 1