"""One snapshot of both audio engines, for telling whether broken audio is the repeater's sound path, the linked
radio's, or neither (RF getting into a USB interface, a card dropping off the bus).

The repeater and the linked radio each run their own PortAudio engine, and 20 ms blocks cross between them through
a pair of `LinkAudio` FIFOs (`LinkRadio.pump`). This puts the two engines' levels and glitch counters side by side,
with the repeater's recent glitch events and how full each direction of the crossing is. It only reads what the
engines already report; nothing here touches a device or the transmitter.
"""
from __future__ import annotations

from typing import Any, Optional

from audio_io.engine import GLITCH_COUNTERS

from .service.core_handle import CoreError, CoreUnavailable
from .split import safe_status

DIAGNOSTICS_VERSION = 1
GLITCH_EVENTS_KEPT = 50
# A linked-radio stream restart this recent is worth calling out.
RECENT_RESTART_SECONDS = 600.0
SILENT_DB = -120.0


def _counters(status: dict) -> dict[str, int]:
    return {name: int(status.get(name) or 0) for name in GLITCH_COUNTERS}


def _repeater(status: dict, glitches: list[dict], controller_state: Optional[str]) -> dict:
    return {
        "available": bool(status),
        "enabled": bool(status.get("enabled", False)),
        "running": bool(status.get("running", False)),
        "error": status.get("error"),
        "sample_rate": status.get("sample_rate"),
        "device_sample_rate": status.get("device_sample_rate"),
        "rx_level_db": float(status.get("rx_level_db", SILENT_DB)),
        "cos_open": bool(status.get("cos_open", False)),
        "transmitting": bool(status.get("transmitting", False)),
        "controller_state": controller_state,
        **_counters(status),
        "retry_in_seconds": status.get("retry_in_seconds"),
        "lost_for_seconds": status.get("lost_for_seconds"),
        "stream_restarts": int(status.get("stream_restarts") or 0),
        "glitch_events": glitches[:GLITCH_EVENTS_KEPT],
    }


def _linked_radio(status: dict) -> dict:
    return {
        "available": bool(status),
        "enabled": bool(status.get("enabled", False)),
        "running": bool(status.get("running", False)),
        "error": status.get("error"),
        "sample_rate": status.get("sample_rate"),
        "device_sample_rate": status.get("device_sample_rate"),
        "rx_level_db": float(status.get("rx_level_db", SILENT_DB)),
        "receiving": bool(status.get("receiving", False)),
        "transmitting": bool(status.get("transmitting", False)),
        **_counters(status),
        "stream_restarted_seconds_ago": status.get("stream_restarted_seconds_ago"),
        "stream_restarts": int(status.get("stream_restarts") or 0),
        "ptt_keyed_count": int(status.get("ptt_keyed_count") or 0),
        "ptt_last_keyed_seconds_ago": status.get("ptt_last_keyed_seconds_ago"),
    }


def _hints(repeater: dict, link: dict, mapped_hints: list[str]) -> list[str]:
    hints = list(mapped_hints)
    if repeater["lost_for_seconds"] is not None:
        hints.append(
            f"The repeater's sound card dropped out {repeater['lost_for_seconds']:.0f} s ago (USB unplug or reset) "
            "and is not back yet."
        )
    restarted = link["stream_restarted_seconds_ago"]
    if link["enabled"] and restarted is not None and restarted < RECENT_RESTART_SECONDS:
        hints.append(
            f"The linked radio's audio stream died and was restarted {restarted:.0f} s ago (USB unplug or reset)."
        )
    return hints


def mapped_devices_snapshot(service: Any, local: Any) -> Optional[dict]:
    """Mapped device nodes from the core process. None when the core is away or split mode has no snapshot yet."""
    try:
        if getattr(service, "is_remote", False):
            return dict(service.hardware_status("mapped_devices"))
        if local is not None:
            return local.status()
    except CoreUnavailable:
        return None
    return None


def audio_diagnostics(
    live_status: dict,
    link_status: dict,
    glitches: list[dict],
    *,
    controller_state: Optional[str],
    mapped_devices: Optional[dict],
    now: float,
) -> dict:
    """The snapshot from each engine's status (an empty dict when it cannot be read: the core is away) and the
    repeater's glitch events, newest first."""
    repeater = _repeater(live_status, glitches, controller_state)
    link = _linked_radio(link_status)
    mapped = mapped_devices or {"devices": [], "missing_count": 0, "hints": []}
    return {
        "version": DIAGNOSTICS_VERSION,
        "generated_at": now,
        "repeater": repeater,
        "linked_radio": link,
        "crossing": link_status.get("crossing"),
        "link_keyups": list(link_status.get("keyups") or []),
        "meta": {
            "live_audio_enabled": repeater["enabled"],
            "link_radio_enabled": link["enabled"],
            "hints": _hints(repeater, link, list(mapped.get("hints") or [])),
            "mapped_devices": list(mapped.get("devices") or []),
            # The radio's own zone, for matching a key-up to a listener's report from somewhere else.
            "utc_offset_minutes": int(link_status.get("utc_offset_minutes") or 0),
        },
    }


def collect_audio_diagnostics(
    service: Any,
    live_audio: Any,
    link_radio: Any,
    *,
    mapped_devices: Any = None,
    now: float,
) -> dict:
    """The snapshot from the running parts. Never raises for a core that is away: that side reads as unavailable."""
    try:
        controller_state: Optional[str] = service.snapshot().state
    except CoreError:
        controller_state = None
    return audio_diagnostics(
        safe_status(live_audio),
        safe_status(link_radio) if link_radio is not None else {},
        list(reversed(live_audio.glitches)),
        controller_state=controller_state,
        mapped_devices=mapped_devices_snapshot(service, mapped_devices),
        now=now,
    )
