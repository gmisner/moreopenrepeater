"""Lab file control for mock site-session freshness (#604).

Applies touch/disconnect updates to a shared ``MockSiteDirectory`` from a
revisioned JSON file. Handset signaling must not drive site liveness — only
this control surface and in-process fixtures may update mock site sessions.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub.site_session")

_CONTROL_OPS = frozenset({"touch", "touch_all", "disconnect"})
_FORBIDDEN_COMMAND_KEYS = frozenset({"monotonic_s"})


class ControlBatchError(ValueError):
    """Invalid external control batch — state must not change."""


def _require_positive_int_revision(value: object) -> int:
    if type(value) is not int:
        raise ValueError("revision must be a positive integer")
    if value < 1:
        raise ValueError("revision must be >= 1")
    return value


def validate_external_commands(commands: list[Any]) -> list[dict[str, Any]]:
    """Validate a control batch; raises before any site state mutation."""
    if not isinstance(commands, list) or not commands:
        raise ControlBatchError("commands must be a non-empty list")
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(commands):
        if not isinstance(raw, dict):
            raise ControlBatchError(f"commands[{index}] must be an object")
        forbidden = _FORBIDDEN_COMMAND_KEYS & raw.keys()
        if forbidden:
            raise ControlBatchError(f"commands[{index}] forbids external keys: {sorted(forbidden)}")
        op = raw.get("op")
        if not isinstance(op, str) or op not in _CONTROL_OPS:
            raise ControlBatchError(f"commands[{index}] has unknown op {op!r}")
        if op in ("touch", "disconnect"):
            site_id = raw.get("site_id")
            if not isinstance(site_id, str) or not site_id.strip():
                raise ControlBatchError(f"commands[{index}] {op} requires site_id")
        normalized.append(raw)
    return normalized


def apply_external_site_session_commands(
    sites: MockSiteDirectory,
    commands: list[dict[str, Any]],
    *,
    monotonic_now: float,
) -> list[str]:
    """Apply a validated external batch using the Hub monotonic clock only."""
    validated = validate_external_commands(commands)
    outcomes: list[str] = []
    for raw in validated:
        op = raw["op"]
        if op == "touch_all":
            sites.touch_all(monotonic_now)
            outcomes.append("touch_all")
            continue
        site_id = raw["site_id"]
        if op == "touch":
            sites.touch_site(site_id, monotonic_now)
            outcomes.append(f"touch {site_id}")
        elif op == "disconnect":
            sites.mark_disconnected(site_id)
            outcomes.append(f"disconnect {site_id}")
    return outcomes


def parse_control_document(text: str) -> tuple[int, list[dict[str, Any]]]:
    """Parse a lab control file body. ``revision`` is required and must be a positive int."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("control document must be a JSON object")
    if "revision" not in data:
        raise ValueError("revision is required")
    revision = _require_positive_int_revision(data["revision"])
    batch = data.get("commands") or data.get("batch")
    if batch is None:
        raise ValueError("commands is required")
    if not isinstance(batch, list):
        raise ValueError("commands must be a list")
    return revision, batch


@dataclass
class SiteSessionControlSettings:
    control_file: str | None = None
    poll_interval_s: float = 0.25


@dataclass
class SiteSessionControlService:
    sites: MockSiteDirectory
    settings: SiteSessionControlSettings
    _monotonic: Callable[[], float] = field(default_factory=time.monotonic)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _last_revision: int = field(default=0, init=False)

    def start(self) -> None:
        if not self.settings.control_file:
            return
        self._thread = threading.Thread(target=self._run, name="arc-hub-site-session", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def apply_revision(self, revision: int, commands: list[Any], *, monotonic_now: float | None = None) -> list[str]:
        """Apply one control revision if strictly newer than the last accepted revision."""
        if type(revision) is not int or revision < 1:
            raise ControlBatchError("revision must be a positive integer")
        if revision <= self._last_revision:
            raise ControlBatchError(
                f"revision {revision} is not newer than last applied {self._last_revision}"
            )
        validated = validate_external_commands(commands)
        mono = monotonic_now if monotonic_now is not None else self._monotonic()
        outcomes = apply_external_site_session_commands(self.sites, validated, monotonic_now=mono)
        self._last_revision = revision
        return outcomes

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if self.settings.control_file:
                    self._poll_file()
                else:
                    self._stop.wait(self.settings.poll_interval_s)
            except Exception:  # noqa: BLE001 — control worker must survive bad files
                _logger.exception("site-session control worker error; continuing")
                self._stop.wait(self.settings.poll_interval_s)

    def _poll_file(self) -> None:
        path = Path(self.settings.control_file or "")
        if not path.is_file():
            self._stop.wait(self.settings.poll_interval_s)
            return
        try:
            text = path.read_text(encoding="utf-8")
            revision, commands = parse_control_document(text)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            _logger.warning("site-session control file ignored: %s", exc)
            self._stop.wait(self.settings.poll_interval_s)
            return
        if revision <= self._last_revision:
            self._stop.wait(self.settings.poll_interval_s)
            return
        try:
            outcomes = self.apply_revision(revision, commands)
        except ControlBatchError as exc:
            _logger.warning("site-session control batch rejected: %s", exc)
            self._stop.wait(self.settings.poll_interval_s)
            return
        if outcomes:
            _logger.info("site-session file applied revision=%s %s", revision, "; ".join(outcomes))
        self._stop.wait(self.settings.poll_interval_s)