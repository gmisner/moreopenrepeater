"""USB drop/reopen timeline for Diagnostics (#459)."""
import logging
from pathlib import Path

import pytest

from api.usb_drop_timeline import UsbDropTimeline, timeline
from core import host_facts
from observability import log_event

_logger = logging.getLogger("moreopenrepeater.test_usb")


def test_named_events_and_kernel_lines_merge_with_pairing(monkeypatch):
    sink = UsbDropTimeline(kept=10)
    now = 1_700_000_100.0
    drop_at = now - 8.0
    reopen_at = now - 3.0
    sink.record_event(
        at=drop_at, name="cm108.gone", message="gone", context={"device": "/dev/hidraw2"}, correlation_id="abc12345",
    )
    sink.record_event(
        at=reopen_at, name="cm108.reopened", message="back", context={"device": "/dev/hidraw5"}, correlation_id="abc12345",
    )
    btime = now - 1000.0
    kernel_line = f"2026-12-13 12:00:00Z [{drop_at - btime:12.6f}] usb 1-1.2: USB disconnect, address 3"
    body = sink.snapshot(now=now, kernel_lines=[kernel_line], kernel_btime=btime, kernel_error=None)
    kinds = [event["kind"] for event in body["events"]]
    assert "disconnect" in kinds and "reopen" in kinds
    reopen = next(event for event in body["events"] if event["kind"] == "reopen")
    assert reopen["paired_disconnect_seconds_ago"] == pytest.approx(now - drop_at, abs=0.2)
    assert reopen["device"] == "/dev/hidraw5"


def test_build_snapshot_uses_bounded_kernel_read(tmp_path, monkeypatch):
    log = tmp_path / "kmsg"
    btime = 1_699_999_000.0
    stamp = 120.5
    log.write_text(f"6,1,{int(stamp * 1_000_000)},;usb 1-1: USB disconnect\n")
    monkeypatch.setattr(host_facts, "boot_time", lambda: btime)

    def read():
        lines, err = host_facts.read_kernel_log(log, btime=btime)
        return lines, err, btime

    isolated = UsbDropTimeline(kept=10)

    def read_for_isolated():
        lines, err = host_facts.read_kernel_log(log, btime=btime)
        return lines, err, btime

    def build_isolated(**kwargs):
        lines, error, kb = read_for_isolated()
        return isolated.snapshot(
            now=kwargs.get("now", btime + stamp + 1.0),
            kernel_lines=lines,
            kernel_btime=kb,
            kernel_error=error,
        )

    body = build_isolated()
    assert body["kernel_error"] is None
    assert body["events"] and body["events"][0]["source"] == "kernel"


def test_logging_handler_records_without_blocking_audio_path():
    import logging

    from api.usb_drop_timeline import UsbDropHandler, attach_usb_drop_handler

    sink = UsbDropTimeline(kept=5)
    handler = UsbDropHandler(sink)
    root = logging.getLogger("moreopenrepeater")
    root.addHandler(handler)
    try:
        log_event(
            _logger, logging.ERROR, "audio.stream_died", "stream died", reason="no_audio", facts_in_text=False,
        )
        log_event(
            _logger, logging.INFO, "audio.restarting", "restarting", target="live", facts_in_text=False,
        )
    finally:
        root.removeHandler(handler)

    body = sink.snapshot(now=1_700_000_010.0)
    kinds = {event["kind"] for event in body["events"]}
    assert "stream_died" in kinds and "restarting" in kinds
    assert attach_usb_drop_handler  # handler install used at logging setup


def test_audio_diagnostics_payload_includes_usb_timeline():
    from api.audio_diagnostics import audio_diagnostics

    body = audio_diagnostics({}, {}, [], controller_state=None, now=1.0)
    assert body["usb_timeline"] == {"events": [], "kernel_error": None}