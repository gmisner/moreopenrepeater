"""Lab control plane for mock site-session freshness (#604).

Applies touch/disconnect updates to a shared ``MockSiteDirectory`` from a
revisioned JSON file and/or a loopback Unix stream socket. Handset signaling
must not drive site liveness — only this control surface and in-process
fixtures may call ``MockSiteDirectory.touch_site`` / ``mark_disconnected``.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .mock_sites import MockSiteDirectory

_logger = logging.getLogger("moreopenrepeater.arc_command_hub.site_session")

_CONTROL_OPS = frozenset({"touch", "touch_all", "disconnect"})


def apply_site_session_commands(
    sites: MockSiteDirectory,
    commands: list[dict[str, Any]],
    *,
    monotonic_now: float,
) -> list[str]:
    """Apply a batch of lab commands; returns human-readable outcomes."""
    outcomes: list[str] = []
    for raw in commands:
        op = raw.get("op")
        if op not in _CONTROL_OPS:
            outcomes.append(f"skip unknown op {op!r}")
            continue
        if op == "touch_all":
            sites.touch_all(monotonic_now)
            outcomes.append("touch_all")
            continue
        site_id = raw.get("site_id")
        if not isinstance(site_id, str) or not site_id:
            outcomes.append(f"skip {op} without site_id")
            continue
        if op == "touch":
            mono = raw.get("monotonic_s")
            touch_at = float(mono) if mono is not None else monotonic_now
            sites.touch_site(site_id, touch_at)
            outcomes.append(f"touch {site_id}")
        elif op == "disconnect":
            sites.mark_disconnected(site_id)
            outcomes.append(f"disconnect {site_id}")
    return outcomes


def parse_control_document(text: str) -> tuple[int | None, list[dict[str, Any]]]:
    """Parse a lab control file body. Returns (revision, commands)."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("control document must be a JSON object")
    revision = data.get("revision")
    rev: int | None = int(revision) if revision is not None else None
    batch = data.get("commands") or data.get("batch") or []
    if not isinstance(batch, list):
        raise ValueError("commands must be a list")
    return rev, batch


@dataclass
class SiteSessionControlSettings:
    control_file: str | None = None
    control_socket: str | None = None
    poll_interval_s: float = 0.25


@dataclass
class SiteSessionControlService:
    sites: MockSiteDirectory
    settings: SiteSessionControlSettings
    _monotonic: Callable[[], float] = field(default_factory=time.monotonic)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _last_revision: int | None = field(default=None, init=False)
    _socket_server: socket.socket | None = field(default=None, init=False)

    def start(self) -> None:
        if not self.settings.control_file and not self.settings.control_socket:
            return
        if self.settings.control_socket:
            self._start_socket_listener()
        self._thread = threading.Thread(target=self._run, name="arc-hub-site-session", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._socket_server is not None:
            try:
                self._socket_server.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _start_socket_listener(self) -> None:
        path = self.settings.control_socket
        if not path:
            return
        sock_path = Path(path)
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        if sock_path.exists():
            sock_path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(sock_path))
        os.chmod(sock_path, 0o600)
        server.listen(8)
        server.settimeout(0.5)
        self._socket_server = server
        _logger.info("site-session lab control socket %s", sock_path)

    def _run(self) -> None:
        while not self._stop.is_set():
            if self.settings.control_file:
                self._poll_file()
            if self._socket_server is not None:
                self._accept_one()
            else:
                self._stop.wait(self.settings.poll_interval_s)

        if self.settings.control_socket:
            try:
                Path(self.settings.control_socket).unlink(missing_ok=True)
            except OSError:
                pass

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
        if revision is not None and revision == self._last_revision:
            self._stop.wait(self.settings.poll_interval_s)
            return
        mono = self._monotonic()
        outcomes = apply_site_session_commands(self.sites, commands, monotonic_now=mono)
        if revision is not None:
            self._last_revision = revision
        if outcomes:
            _logger.info("site-session file applied revision=%s %s", revision, "; ".join(outcomes))
        self._stop.wait(self.settings.poll_interval_s)

    def _accept_one(self) -> None:
        assert self._socket_server is not None
        try:
            conn, _addr = self._socket_server.accept()
        except (TimeoutError, InterruptedError):
            return
        except OSError:
            if not self._stop.is_set():
                _logger.exception("site-session control socket accept failed")
            return
        with conn:
            conn.settimeout(2.0)
            try:
                buf = b""
                while b"\n" not in buf and len(buf) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                line = buf.split(b"\n", 1)[0].decode("utf-8", errors="replace").strip()
                if not line:
                    conn.sendall(b'{"ok":false,"error":"empty"}\n')
                    return
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise ValueError("command must be a JSON object")
                commands = payload.get("commands")
                if commands is None:
                    commands = [payload]
                if not isinstance(commands, list):
                    raise ValueError("commands must be a list")
                mono = self._monotonic()
                outcomes = apply_site_session_commands(self.sites, commands, monotonic_now=mono)
                conn.sendall(
                    json.dumps({"ok": True, "outcomes": outcomes}, separators=(",", ":")).encode("utf-8") + b"\n"
                )
            except (json.JSONDecodeError, ValueError) as exc:
                conn.sendall(json.dumps({"ok": False, "error": str(exc)}).encode("utf-8") + b"\n")
            except OSError:
                pass


def send_socket_command(socket_path: str, command: dict[str, Any], *, timeout_s: float = 2.0) -> dict[str, Any]:
    """Test/harness helper: one NDJSON command to the lab control socket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout_s)
        sock.connect(socket_path)
        sock.sendall((json.dumps(command, separators=(",", ":")) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        line = buf.split(b"\n", 1)[0].decode("utf-8")
        return json.loads(line)