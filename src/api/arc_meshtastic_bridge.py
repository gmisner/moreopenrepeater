"""Arc Meshtastic telemetry bridge — phase 2/3 TCP/serial client (#393).

Optional, default-off. Opens a Meshtastic client when enabled + configured.
TCP is the preferred default transport (LAN node on port 4403); serial remains
supported. Never owns GPIO/PTT. Last readings land in local status; when a
callback is set, ArcModule/peer may emit rate-limited `telemetry.report` CBOR.

Requires the optional extra: `pip install moreopenrepeater[meshtastic]`.
Does not import `contracts.arc` (ARC-C-010).
"""
from __future__ import annotations

import importlib.util
import logging
import threading
import time
from typing import Any, Callable, Mapping, Optional

_logger = logging.getLogger("moreopenrepeater.arc.meshtastic")

POLL_SECONDS = 30.0
RETRY_SECONDS = 15.0
DEFAULT_TCP_PORT = 4403


def _package_present() -> bool:
    return importlib.util.find_spec("meshtastic") is not None


def _float_or_none(value: Any) -> Optional[float]:
    if value is None or value is False:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def snapshot_from_node(node: Mapping[str, Any] | None) -> dict[str, Any]:
    """Normalize a Meshtastic node dict into status-friendly telemetry fields."""
    node = node or {}
    metrics = node.get("deviceMetrics") or node.get("device_metrics") or {}
    position = node.get("position") or {}
    user = node.get("user") or {}

    lat = _float_or_none(position.get("latitude"))
    lon = _float_or_none(position.get("longitude"))
    if lat is None:
        raw = position.get("latitudeI")
        if raw is not None:
            try:
                lat = int(raw) / 1e7
            except (TypeError, ValueError):
                lat = None
    if lon is None:
        raw = position.get("longitudeI")
        if raw is not None:
            try:
                lon = int(raw) / 1e7
            except (TypeError, ValueError):
                lon = None

    status_text = str(user.get("longName") or user.get("shortName") or "").strip()[:120]
    return {
        "battery_level": _float_or_none(metrics.get("batteryLevel", metrics.get("battery_level"))),
        "voltage": _float_or_none(metrics.get("voltage")),
        "channel_utilization": _float_or_none(
            metrics.get("channelUtilization", metrics.get("channel_utilization"))
        ),
        "air_util_tx": _float_or_none(metrics.get("airUtilTx", metrics.get("air_util_tx"))),
        "uptime_seconds": _float_or_none(metrics.get("uptimeSeconds", metrics.get("uptime_seconds"))),
        "latitude": lat,
        "longitude": lon,
        "status_text": status_text,
        "at": time.time(),
    }


class ArcMeshtasticBridge:
    """Optional Meshtastic telemetry path beside Arc voice linking."""

    PHASE = 3

    def __init__(
        self,
        config: Callable[[], Mapping[str, Any] | Any],
        *,
        interface_factory: Callable[..., Any] | None = None,
        on_telemetry: Callable[[dict[str, Any]], None] | None = None,
        poll_seconds: float = POLL_SECONDS,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        self._config = config
        self._interface_factory = interface_factory
        self._on_telemetry = on_telemetry
        self._poll_seconds = max(5.0, float(poll_seconds))
        self._retry_seconds = max(5.0, float(retry_seconds))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._iface: Any = None
        self._lock = threading.Lock()
        self._connected = False
        self._hardware_open = False
        self._error: Optional[str] = None
        self._last_telemetry: Optional[dict[str, Any]] = None

    def _cfg(self) -> Any:
        return self._config()

    def _field(self, name: str, default: Any = None) -> Any:
        cfg = self._cfg()
        if isinstance(cfg, Mapping):
            return cfg.get(name, default)
        return getattr(cfg, name, default)

    @property
    def enabled(self) -> bool:
        return bool(self._field("arc_meshtastic_enabled", False))

    @property
    def transport(self) -> str:
        value = str(self._field("arc_meshtastic_transport", "tcp") or "tcp").strip().lower()
        return value if value in ("tcp", "serial") else "tcp"

    @property
    def host(self) -> str:
        return str(self._field("arc_meshtastic_host", "") or "").strip()

    @property
    def port(self) -> int:
        try:
            return int(self._field("arc_meshtastic_port", DEFAULT_TCP_PORT) or DEFAULT_TCP_PORT) & 0xFFFF
        except (TypeError, ValueError):
            return DEFAULT_TCP_PORT

    @property
    def serial_port(self) -> str:
        return str(self._field("arc_meshtastic_serial_port", "") or "").strip()

    def configured(self) -> bool:
        if self.transport == "serial":
            return bool(self.serial_port)
        return bool(self.host) and self.port > 0

    def wanted(self) -> bool:
        return self.enabled and self.configured()

    def status(self) -> dict[str, Any]:
        package_present = _package_present() or self._interface_factory is not None
        with self._lock:
            connected = self._connected
            hardware_open = self._hardware_open
            error = self._error
            last = dict(self._last_telemetry) if self._last_telemetry else None
        note = "Phase 3: local status + rate-limited Arc telemetry.report when peer session is up."
        if self.enabled and not package_present and self._interface_factory is None:
            note = "Install optional extra: pip install 'moreopenrepeater[meshtastic]'."
        return {
            "enabled": self.enabled,
            "phase": self.PHASE,
            "transport": self.transport,
            "host": self.host,
            "port": self.port,
            "serial_port": self.serial_port,
            "configured": self.configured(),
            "connected": connected,
            "hardware_open": hardware_open,
            "meshtastic_package": package_present,
            "last_telemetry": last,
            "error": error,
            "note": note,
        }

    def start(self) -> None:
        """Start background client thread when wanted. Never blocks the caller long."""
        self.stop()
        if not self.wanted():
            return
        if self._interface_factory is None and not _package_present():
            with self._lock:
                self._error = "meshtastic package missing (pip install moreopenrepeater[meshtastic])"
            _logger.info("arc.meshtastic.skipped reason=package_missing")
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="arc-meshtastic", daemon=True)
        self._thread.start()
        _logger.info(
            "arc.meshtastic.started transport=%s host=%s port=%s serial=%s",
            self.transport,
            self.host or "-",
            self.port,
            self.serial_port or "-",
        )

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        self._thread = None
        self._close_iface()
        with self._lock:
            self._connected = False
            self._hardware_open = False

    def _close_iface(self) -> None:
        iface = self._iface
        self._iface = None
        if iface is None:
            return
        try:
            close = getattr(iface, "close", None)
            if callable(close):
                close()
        except Exception:  # noqa: BLE001
            _logger.debug("arc meshtastic close failed", exc_info=True)

    def _open_iface(self) -> Any:
        if self._interface_factory is not None:
            return self._interface_factory(
                transport=self.transport,
                host=self.host,
                port=self.port,
                serial_port=self.serial_port,
            )
        if self.transport == "serial":
            from meshtastic.serial_interface import SerialInterface

            return SerialInterface(devPath=self.serial_port)
        from meshtastic.tcp_interface import TCPInterface

        return TCPInterface(hostname=self.host, portNumber=self.port, connectNow=True)

    def _poll_once(self, iface: Any) -> dict[str, Any]:
        node = None
        getter = getattr(iface, "getMyNodeInfo", None)
        if callable(getter):
            node = getter()
        return snapshot_from_node(node if isinstance(node, Mapping) else None)

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self.wanted():
                break
            try:
                iface = self._open_iface()
                self._iface = iface
                with self._lock:
                    self._hardware_open = True
                    self._connected = True
                    self._error = None
                while not self._stop.is_set() and self.wanted():
                    snap = self._poll_once(iface)
                    with self._lock:
                        self._last_telemetry = snap
                        self._connected = True
                        self._error = None
                    callback = self._on_telemetry
                    if callback is not None:
                        try:
                            callback(snap)
                        except Exception:  # noqa: BLE001
                            _logger.debug("arc meshtastic on_telemetry failed", exc_info=True)
                    if self._stop.wait(self._poll_seconds):
                        break
            except Exception as error:  # noqa: BLE001
                with self._lock:
                    self._connected = False
                    self._hardware_open = False
                    self._error = str(error)[:200]
                _logger.warning("arc.meshtastic.poll_failed error=%s", error)
                self._close_iface()
                if self._stop.wait(self._retry_seconds):
                    break
            else:
                self._close_iface()
                with self._lock:
                    self._connected = False
                    self._hardware_open = False
        self._close_iface()
        with self._lock:
            self._connected = False
            self._hardware_open = False
