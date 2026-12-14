"""Bounded history of USB disconnects and reopens for Diagnostics (#459).

Structured events from the core (`cm108.reopened`, `audio.stream_died`, ...) are recorded from the
logging thread with no extra work on the audio path. When something asks for a snapshot, recent
USB-related kernel lines can be merged in from a bounded, nonblocking read (`host_facts.read_kernel_log`),
not from a scrape on the audio thread.
"""
from __future__ import annotations

import collections
import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from observability.events import EXTRA_KEY, snapshot

EVENTS_KEPT = 30
KERNEL_LINES_SCAN = 120  # recent kernel lines to scan when building a snapshot
CORRELATE_SECONDS = 15.0  # reopen/kernel enumerate within this of a disconnect is "the same drop"

_USB_KERNEL = re.compile(r"usb|hidraw|hid-generic|cm108|aioc|disconnect|reset full-speed|cdc_acm", re.I)
_KERNEL_WALL = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})Z")
_KERNEL_BOOT = re.compile(r"\[\s*(\d+(?:\.\d+)?)\]\s*(.*)")

_WATCHED = frozenset({
    "cm108.reopened",
    "cm108.gone",
    "audio.stream_died",
    "audio.restarting",
    "watchdog.stalled",
})

_logger = logging.getLogger("moreopenrepeater.usb_drop_timeline")


@dataclass(frozen=True)
class _Entry:
    at: float
    kind: str
    source: str
    detail: str
    target: Optional[str] = None
    device: Optional[str] = None
    reason: Optional[str] = None
    correlation_id: Optional[str] = None

    def view(self, *, seconds_ago: float, paired_disconnect_ago: Optional[float]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "at": self.at,
            "seconds_ago": round(max(0.0, seconds_ago), 1),
            "kind": self.kind,
            "source": self.source,
            "detail": self.detail,
        }
        if self.target is not None:
            out["target"] = self.target
        if self.device is not None:
            out["device"] = self.device
        if self.reason is not None:
            out["reason"] = self.reason
        if self.correlation_id is not None:
            out["correlation_id"] = self.correlation_id
        if paired_disconnect_ago is not None:
            out["paired_disconnect_seconds_ago"] = round(paired_disconnect_ago, 1)
        return out


class UsbDropTimeline:
    def __init__(self, kept: int = EVENTS_KEPT) -> None:
        self._kept: collections.deque[_Entry] = collections.deque(maxlen=kept)
        self._lock = threading.Lock()
        self._seen_kernel_keys: set[tuple[float, str]] = set()

    def record_event(
        self,
        *,
        at: float,
        name: str,
        message: Optional[str],
        context: dict[str, Any],
        correlation_id: Optional[str],
    ) -> None:
        entry = _from_named_event(at, name, message, context, correlation_id)
        if entry is None:
            return
        with self._lock:
            self._kept.append(entry)

    def ingest_kernel_lines(self, lines: list[str], *, btime: Optional[float], now: float) -> None:
        """Merge kernel USB lines into the timeline (deduped). Called off the audio path."""
        for line in lines[-KERNEL_LINES_SCAN:]:
            if not _USB_KERNEL.search(line):
                continue
            at = _kernel_line_time(line, btime=btime, now=now)
            if at is None:
                continue
            message = _kernel_message(line)
            if not message or not _USB_KERNEL.search(message):
                continue
            kind = _kernel_kind(message)
            key = (round(at, 2), message[:200])
            with self._lock:
                if key in self._seen_kernel_keys:
                    continue
                if len(self._seen_kernel_keys) > (self._kept.maxlen or EVENTS_KEPT) * 4:
                    self._seen_kernel_keys.clear()
                self._seen_kernel_keys.add(key)
                self._kept.append(
                    _Entry(at=at, kind=kind, source="kernel", detail=message[:240]),
                )

    def snapshot(
        self,
        *,
        now: float,
        kernel_lines: Optional[list[str]] = None,
        kernel_btime: Optional[float] = None,
        kernel_error: Optional[str] = None,
    ) -> dict[str, Any]:
        if kernel_lines is not None:
            self.ingest_kernel_lines(kernel_lines, btime=kernel_btime, now=now)
        with self._lock:
            rows = list(self._kept)
        rows.sort(key=lambda entry: entry.at, reverse=True)
        disconnect_times = [entry.at for entry in rows if entry.kind == "disconnect"]
        events = []
        for entry in rows[:EVENTS_KEPT]:
            paired = _paired_disconnect(entry, disconnect_times, now)
            events.append(entry.view(seconds_ago=now - entry.at, paired_disconnect_ago=paired))
        return {
            "events": events,
            "kernel_error": kernel_error,
        }


_timeline: Optional[UsbDropTimeline] = None
_handler_installed = False


def timeline() -> UsbDropTimeline:
    global _timeline
    if _timeline is None:
        _timeline = UsbDropTimeline()
    return _timeline


class UsbDropHandler(logging.Handler):
    """Records USB-related structured events into the process timeline."""

    def __init__(self, sink: UsbDropTimeline) -> None:
        super().__init__(level=logging.INFO)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        try:
            structured = getattr(record, EXTRA_KEY, None)
            if not structured:
                return
            name = structured.get("event")
            if name not in _WATCHED:
                return
            snap = snapshot(record)
            self._sink.record_event(
                at=record.created,
                name=name,
                message=structured.get("message"),
                context=dict(structured.get("context") or {}),
                correlation_id=structured.get("correlation_id") or snap.correlation_id,
            )
        except Exception:  # noqa: BLE001 - logging must never break
            self.handleError(record)


def attach_usb_drop_handler(logger: logging.Logger) -> UsbDropTimeline:
    """Install the timeline handler once on the project logger."""
    global _handler_installed
    sink = timeline()
    if not _handler_installed:
        handler = UsbDropHandler(sink)
        handler._moreopenrepeater_managed = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
        _handler_installed = True
    return sink


def build_snapshot(
    *,
    now: float,
    read_kernel: Callable[[], tuple[Optional[list[str]], Optional[str], Optional[float]]],
) -> dict[str, Any]:
    """Snapshot for the API or control socket: merges a bounded kernel read when available."""
    lines, error, btime = read_kernel()
    return timeline().snapshot(now=now, kernel_lines=lines, kernel_btime=btime, kernel_error=error)


def _from_named_event(
    at: float,
    name: str,
    message: Optional[str],
    context: dict[str, Any],
    correlation_id: Optional[str],
) -> Optional[_Entry]:
    detail = (message or name)[:240]
    if name == "cm108.reopened":
        device = context.get("device")
        return _Entry(
            at=at, kind="reopen", source="cm108", detail=detail,
            device=str(device) if device else None, correlation_id=correlation_id,
        )
    if name == "cm108.gone":
        device = context.get("device")
        return _Entry(
            at=at, kind="disconnect", source="cm108", detail=detail,
            device=str(device) if device else None, correlation_id=correlation_id,
        )
    if name == "audio.stream_died":
        reason = context.get("reason")
        return _Entry(
            at=at, kind="stream_died", source="audio", detail=detail,
            reason=str(reason) if reason else None, correlation_id=correlation_id,
        )
    if name == "audio.restarting":
        target = context.get("target")
        return _Entry(
            at=at, kind="restarting", source="audio", detail=detail,
            target=str(target) if target else None, correlation_id=correlation_id,
        )
    if name == "watchdog.stalled":
        part = context.get("part")
        extra = f" ({part})" if part else ""
        return _Entry(
            at=at, kind="watchdog_stalled", source="watchdog", detail=(detail + extra)[:240],
            correlation_id=correlation_id,
        )
    return None


def _kernel_message(line: str) -> str:
    match = _KERNEL_BOOT.search(line)
    if match:
        return match.group(2).strip()
    parts = line.split("] ", 1)
    return parts[1].strip() if len(parts) == 2 else line.strip()


def _kernel_kind(message: str) -> str:
    lower = message.lower()
    if "disconnect" in lower or "gone" in lower or "disabled by hub" in lower:
        return "disconnect"
    if "reopen" in lower or "new full-speed" in lower or "new high-speed" in lower or "new address" in lower:
        return "reopen"
    if "reset" in lower:
        return "reset"
    return "kernel_usb"


def _kernel_line_time(line: str, *, btime: Optional[float], now: float) -> Optional[float]:
    wall = _KERNEL_WALL.match(line)
    if wall:
        try:
            stamp = datetime.strptime(wall.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return stamp.timestamp()
        except ValueError:
            pass
    boot = _KERNEL_BOOT.search(line)
    if boot and btime is not None:
        try:
            return btime + float(boot.group(1))
        except ValueError:
            pass
    return None


def _paired_disconnect(entry: _Entry, disconnect_times: list[float], now: float) -> Optional[float]:
    if entry.kind not in {"reopen", "restarting", "reset", "kernel_usb"}:
        return None
    best: Optional[float] = None
    for at in disconnect_times:
        if at > entry.at or entry.at - at > CORRELATE_SECONDS:
            continue
        age = now - at
        if best is None or age < best:
            best = age
    return best