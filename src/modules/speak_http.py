"""Lab ``POST /speak`` on a module's health HTTP port (#221 / #230).

Applies the same stale / duplicate screening as the core (`screen_speak_request`)
without keying a transmitter. Shared by the reference module and future
extractions.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Callable, Optional

from contracts import (
    Header,
    IdempotencyLedger,
    Source,
    SpeakDecision,
    SpeakRequest,
    SpeakStatus,
    StructuredError,
    new_id,
    screen_speak_request,
    utc_now,
)


class ModuleSpeakState:
    """In-process speak.request screener (lab only; never owns PTT)."""

    def __init__(
        self,
        *,
        module_id: str,
        module_version: str,
        boot_id: str,
        next_seq: Callable[[], int],
        ledger: Optional[IdempotencyLedger] = None,
    ) -> None:
        self._module_id = module_id
        self._module_version = module_version
        self._boot_id = boot_id
        self._next_seq = next_seq
        self._ledger = ledger or IdempotencyLedger(max_entries=64)

    @property
    def ledger(self) -> IdempotencyLedger:
        return self._ledger

    def decide(self, request: SpeakRequest, *, now: Optional[datetime] = None) -> SpeakDecision:
        when = now or utc_now()
        status, error = screen_speak_request(request, when, self._ledger)
        transmission_id = new_id() if status is SpeakStatus.ACCEPTED else None
        return SpeakDecision(
            header=Header(
                schema_version=1,
                message_id=new_id(),
                emitted_at=utc_now(),
                boot_id=self._boot_id,
                seq=self._next_seq(),
                source=Source(module=self._module_id, version=self._module_version),
                request_id=request.header.message_id,
            ),
            status=status,
            transmission_id=transmission_id,
            error=error,
        )

    def handle_post(self, path: str, raw: bytes) -> tuple[int, str, bytes]:
        if path != "/speak":
            return 404, "application/json", b'{"error":"not_found"}'
        try:
            request = SpeakRequest.model_validate_json(raw)
            decision = self.decide(request)
        except Exception:  # noqa: BLE001 - bad client input stays on this connection
            err = StructuredError(code="request.invalid", message="Speak request was rejected.")
            return 400, "application/json", json.dumps({"error": err.model_dump()}).encode()
        return 200, "application/json", decision.model_dump_json().encode("utf-8")