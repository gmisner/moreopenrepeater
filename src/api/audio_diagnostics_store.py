"""Cumulative audio glitch, crossing, and stream-restart counters for Diagnostics.

The engines reset their PortAudio counters every time they restart, which is
exactly when the dashboard needs the history (after a USB drop). This ledger
keeps running totals on disk under ``data/``, loaded at startup and updated
off the audio threads.
"""
from __future__ import annotations

import logging
import time
from copy import deepcopy
from typing import Any, Callable, Literal, Optional

from audio_io.engine import GLITCH_COUNTERS

from .persistence import StateStore

_logger = logging.getLogger("moreopenrepeater.audio_diagnostics")

STORE_VERSION = 1
SAVE_DEBOUNCE_SECONDS = 30.0

Side = Literal["repeater", "linked_radio"]
CROSSING_KEYS = ("repeater_to_link", "link_to_repeater")
CROSSING_FIELDS = ("overwritten_blocks", "moved_blocks", "dropped_ms", "played_ms")

_EMPTY_GLITCHES = dict.fromkeys(GLITCH_COUNTERS, 0)
_EMPTY_CROSSING = {key: dict.fromkeys(CROSSING_FIELDS, 0) for key in CROSSING_KEYS}


def _empty_payload() -> dict[str, Any]:
    return {
        "version": STORE_VERSION,
        "saved_at": 0.0,
        "repeater": {**_EMPTY_GLITCHES, "stream_restarts": 0},
        "linked_radio": {**_EMPTY_GLITCHES, "stream_restarts": 0},
        "crossing": deepcopy(_EMPTY_CROSSING),
    }


def _coerce_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _direction_stats(source: dict, sink: dict, now: float, persisted: dict, baseline: dict) -> dict:
    last = source.get("radio_last_moved_at")
    return {
        "waiting_blocks": int(source.get("radio_blocks_waiting") or 0),
        "overwritten_blocks": persisted["overwritten_blocks"] + _coerce_int(source["radio_blocks_overwritten"]) - baseline.get(
            "radio_blocks_overwritten", 0
        ),
        "moved_blocks": persisted["moved_blocks"] + _coerce_int(source["radio_blocks_moved"]) - baseline.get("radio_blocks_moved", 0),
        "last_moved_seconds_ago": now - last if last is not None else None,
        "queued_ms": round(float(sink.get("phone_ms_queued") or 0), 1),
        "dropped_ms": persisted["dropped_ms"]
        + round(float(sink.get("phone_ms_dropped") or 0), 1)
        - float(baseline.get("phone_ms_dropped") or 0),
        "played_ms": persisted["played_ms"]
        + round(float(sink.get("phone_ms_played") or 0), 1)
        - float(baseline.get("phone_ms_played") or 0),
    }


class AudioDiagnosticsStore:
    def __init__(self, store: Optional[StateStore] = None, *, clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._clock = clock
        self._data = _empty_payload()
        self._engine_baseline: dict[Side, dict[str, int]] = {}
        self._bridge_baseline: Optional[tuple[dict, dict]] = None
        self._dirty = False
        self._save_handle: Any = None
        self._loop: Any = None
        if store is not None:
            loaded = store.load()
            if isinstance(loaded, dict):
                self._data = self._normalize(loaded)

    def attach_loop(self, loop) -> None:
        self._loop = loop

    def glitch_counts(self, side: Side, engine: Any) -> dict[str, int]:
        totals = {name: _coerce_int(self._data[side].get(name)) for name in GLITCH_COUNTERS}
        if engine is None:
            return totals
        live = engine.glitch_counts()
        baseline = self._engine_baseline.get(side, _EMPTY_GLITCHES)
        return {name: totals[name] + _coerce_int(live.get(name)) - baseline.get(name, 0) for name in GLITCH_COUNTERS}

    def stream_restarts(self, side: Side) -> int:
        return _coerce_int(self._data[side].get("stream_restarts"))

    def note_stream_restart(self, side: Side) -> None:
        self._data[side]["stream_restarts"] = self.stream_restarts(side) + 1
        self._mark_dirty()

    def begin_engine(self, side: Side, engine: Any) -> None:
        self._engine_baseline[side] = dict(engine.glitch_counts()) if engine is not None else dict(_EMPTY_GLITCHES)

    def stage_engine_glitches(self, side: Side, engine: Any) -> None:
        """Roll running engine counters into the ledger without stopping the engine."""
        if engine is None:
            return
        baseline = self._engine_baseline.setdefault(side, dict(_EMPTY_GLITCHES))
        live = engine.glitch_counts()
        changed = False
        for name in GLITCH_COUNTERS:
            delta = _coerce_int(live.get(name)) - _coerce_int(baseline.get(name))
            if delta:
                self._data[side][name] = _coerce_int(self._data[side].get(name)) + delta
                changed = True
            baseline[name] = _coerce_int(live.get(name))
        if changed:
            self._mark_dirty()

    def end_engine(self, side: Side, engine: Any) -> None:
        if engine is not None:
            self.stage_engine_glitches(side, engine)
        self._engine_baseline.pop(side, None)

    def begin_bridge(self, repeater_side: Any, link_side: Any) -> None:
        if repeater_side is None or link_side is None:
            self._bridge_baseline = None
            return
        self._bridge_baseline = (repeater_side.stats(), link_side.stats())

    def end_bridge(self, repeater_side: Any, link_side: Any) -> None:
        if repeater_side is None or link_side is None:
            self._bridge_baseline = None
            return
        self.stage_bridge(repeater_side, link_side)
        self._bridge_baseline = None

    def crossing(self, repeater_side: Any, link_side: Any, *, now: float) -> Optional[dict]:
        if repeater_side is None or link_side is None:
            return None
        repeater_stats, link_stats = repeater_side.stats(), link_side.stats()
        base_repeater, base_link = self._bridge_baseline or ({}, {})

        def persisted_for(key: str) -> dict:
            return {field: _coerce_int(self._data["crossing"][key].get(field)) for field in CROSSING_FIELDS}

        return {
            "repeater_to_link": _direction_stats(
                repeater_stats, link_stats, now, persisted_for("repeater_to_link"), base_repeater
            ),
            "link_to_repeater": _direction_stats(
                link_stats, repeater_stats, now, persisted_for("link_to_repeater"), base_link
            ),
        }

    def flush(self) -> None:
        """Merge any live sessions and write now. Safe from shutdown."""
        self._cancel_save_timer()
        if self._store is None:
            return
        try:
            payload = self._payload()
            self._store.save(payload)
            self._dirty = False
        except OSError:
            _logger.exception("could not save audio diagnostics counters")

    def request_save(self) -> None:
        if self._store is None or self._loop is None or not self._dirty:
            return
        if self._save_handle is not None:
            return
        self._save_handle = self._loop.call_later(SAVE_DEBOUNCE_SECONDS, self._debounced_save)

    def _debounced_save(self) -> None:
        self._save_handle = None
        if not self._dirty or self._store is None:
            return
        self._loop.run_in_executor(None, self._write_async)

    def _write_async(self) -> None:
        try:
            self._store.save(self._payload())
            self._dirty = False
        except OSError:
            _logger.exception("could not save audio diagnostics counters")

    def _mark_dirty(self) -> None:
        self._dirty = True
        self.request_save()

    def _cancel_save_timer(self) -> None:
        if self._save_handle is not None:
            self._save_handle.cancel()
        self._save_handle = None

    def stage_bridge(self, repeater_side: Any, link_side: Any) -> None:
        """Roll running bridge counters into the ledger."""
        if repeater_side is None or link_side is None or self._bridge_baseline is None:
            return
        before = deepcopy(self._data["crossing"])
        self._merge_bridge_stats_into(self._data, repeater_side.stats(), link_side.stats())
        base_repeater, base_link = self._bridge_baseline
        self._bridge_baseline = (repeater_side.stats(), link_side.stats())
        if self._data["crossing"] != before:
            self._mark_dirty()

    def _payload(self) -> dict:
        payload = deepcopy(self._data)
        payload["version"] = STORE_VERSION
        payload["saved_at"] = self._clock()
        return payload

    def _merge_bridge_stats_into(self, data: dict, repeater_stats: dict, link_stats: dict) -> None:
        base_repeater, base_link = self._bridge_baseline or ({}, {})
        deltas = {
            "repeater_to_link": (
                repeater_stats,
                link_stats,
                base_repeater,
                base_link,
            ),
            "link_to_repeater": (
                link_stats,
                repeater_stats,
                base_link,
                base_repeater,
            ),
        }
        for key, (source, sink, base_source, base_sink) in deltas.items():
            section = data["crossing"][key]
            section["overwritten_blocks"] = _coerce_int(section["overwritten_blocks"]) + _coerce_int(
                source["radio_blocks_overwritten"]
            ) - _coerce_int(base_source.get("radio_blocks_overwritten"))
            section["moved_blocks"] = _coerce_int(section["moved_blocks"]) + _coerce_int(source["radio_blocks_moved"]) - _coerce_int(
                base_source.get("radio_blocks_moved")
            )
            dropped = round(float(sink.get("phone_ms_dropped") or 0), 1) - float(base_sink.get("phone_ms_dropped") or 0)
            played = round(float(sink.get("phone_ms_played") or 0), 1) - float(base_sink.get("phone_ms_played") or 0)
            section["dropped_ms"] = round(float(section.get("dropped_ms") or 0) + dropped, 1)
            section["played_ms"] = round(float(section.get("played_ms") or 0) + played, 1)

    def _normalize(self, loaded: dict) -> dict:
        data = _empty_payload()
        for side in ("repeater", "linked_radio"):
            block = loaded.get(side) if isinstance(loaded.get(side), dict) else {}
            for name in GLITCH_COUNTERS:
                data[side][name] = _coerce_int(block.get(name))
            data[side]["stream_restarts"] = _coerce_int(block.get("stream_restarts"))
        crossing = loaded.get("crossing") if isinstance(loaded.get("crossing"), dict) else {}
        for key in CROSSING_KEYS:
            section = crossing.get(key) if isinstance(crossing.get(key), dict) else {}
            for field in CROSSING_FIELDS:
                value = section.get(field)
                data["crossing"][key][field] = round(float(value), 1) if field.endswith("_ms") else _coerce_int(value)
        return data