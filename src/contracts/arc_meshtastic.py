"""Meshtastic → Arc telemetry mapping (discovery / phase 0).

No serial, TCP, or `meshtastic` package import. Callers pass plain dicts
shaped like Meshtastic device metrics / position. Voice and PTT are out of
scope — see docs/research/arc-meshtastic-telemetry-bridge.md.

Lives under contracts (not api) so ARC-C-010 keeps the API import surface
limited to peer/transport until a real bridge module lands.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from . import new_id, utc_now
from .arc import ServiceClass, TelemetryReading, TelemetryReport

_READING_KEYS = (
    ("battery_level", "battery_pct", "%"),
    ("voltage", "voltage", "V"),
    ("channel_utilization", "channel_util_pct", "%"),
    ("air_util_tx", "air_util_tx_pct", "%"),
    ("uptime_seconds", "uptime_s", "s"),
)


def _clip_status(text: str) -> str:
    return text.strip()[:120]


def _float_or_none(value: Any) -> Optional[float]:
    if value is None or value is False:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def map_meshtastic_telemetry(
    *,
    device_metrics: Mapping[str, Any] | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    status_text: str = "",
    frequency_mhz: float | None = None,
    tone_hz: float | None = None,
    from_site: str = "site_local",
    to_site: str = "site_peer",
    service_class: ServiceClass = ServiceClass.AMATEUR,
    seq: int = 0,
    message_id: str | None = None,
    boot_id: str | None = None,
    correlation_id: str | None = None,
) -> TelemetryReport:
    """Build an Arc `telemetry.report` from Meshtastic-like fields.

    Unknown / non-numeric metrics are skipped. Does not open hardware.
    """
    readings: list[TelemetryReading] = []
    metrics = device_metrics or {}
    for src, name, unit in _READING_KEYS:
        value = _float_or_none(metrics.get(src))
        if value is None:
            continue
        readings.append(TelemetryReading(name=name, value=value, unit=unit))

    mid = message_id or new_id()
    return TelemetryReport(
        schema_version=1,
        message_id=mid,
        emitted_at=utc_now(),
        boot_id=boot_id or new_id(),
        seq=seq,
        from_site=from_site,
        to_site=to_site,
        service_class=service_class,
        correlation_id=correlation_id,
        status_text=_clip_status(status_text),
        frequency_mhz=frequency_mhz,
        tone_hz=tone_hz,
        latitude=latitude,
        longitude=longitude,
        readings=readings,
    )
