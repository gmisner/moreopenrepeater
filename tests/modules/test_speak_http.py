"""Shared lab speak.request handler (#230 slice 5). Simulation only."""
from __future__ import annotations

from datetime import timedelta

import pytest

from contracts import SpeakDecision, SpeakRequest, SpeakStatus, new_id, utc_now
from contracts import Header, Priority, Source
from modules.speak_http import ModuleSpeakState


def _speak(*, key: str | None = None, expired: bool = False) -> SpeakRequest:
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
        idempotency_key=key or new_id(),
        topic="module.reference",
        priority=Priority.NORMAL,
        deadline=deadline,
        text="hello",
    )


def test_speak_handler_accepts_duplicate_and_expired_rules():
    state = ModuleSpeakState(module_id="reference", module_version="0.1.0", boot_id=new_id(), next_seq=lambda: 1)
    first = _speak(key="dup-key-12345678")
    status, _, body = state.handle_post("/speak", first.model_dump_json().encode())
    assert status == 200 and SpeakDecision.model_validate_json(body).status is SpeakStatus.ACCEPTED

    dup = _speak(key="dup-key-12345678")
    status, _, body = state.handle_post("/speak", dup.model_dump_json().encode())
    assert SpeakDecision.model_validate_json(body).status is SpeakStatus.DUPLICATE

    expired = _speak(expired=True)
    status, _, body = state.handle_post("/speak", expired.model_dump_json().encode())
    assert SpeakDecision.model_validate_json(body).status is SpeakStatus.EXPIRED


def test_speak_handler_unknown_path_is_404():
    state = ModuleSpeakState(module_id="reference", module_version="0.1.0", boot_id=new_id(), next_seq=lambda: 0)
    status, _, _ = state.handle_post("/other", b"{}")
    assert status == 404