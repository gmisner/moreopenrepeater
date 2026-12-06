"""Meshtastic telemetry bridge phase 1 — config + status, no hardware."""
from __future__ import annotations

from api.arc_meshtastic_bridge import ArcMeshtasticBridge
from api.arc_module import ArcModule
from controller.config import RepeaterConfig


def test_defaults_off_and_not_connected():
    bridge = ArcMeshtasticBridge(lambda: RepeaterConfig())
    status = bridge.status()
    assert status["enabled"] is False
    assert status["phase"] == 1
    assert status["connected"] is False
    assert status["hardware_open"] is False
    assert status["last_telemetry"] is None
    assert status["transport"] == "tcp"
    assert status["port"] == 4403


def test_tcp_configured_when_host_set():
    bridge = ArcMeshtasticBridge(
        lambda: RepeaterConfig(
            arc_meshtastic_enabled=True,
            arc_meshtastic_transport="tcp",
            arc_meshtastic_host="10.0.0.5",
            arc_meshtastic_port=4403,
        )
    )
    status = bridge.status()
    assert status["enabled"] is True
    assert status["configured"] is True
    assert status["connected"] is False
    assert status["host"] == "10.0.0.5"


def test_serial_needs_device_path():
    empty = ArcMeshtasticBridge(
        lambda: RepeaterConfig(arc_meshtastic_enabled=True, arc_meshtastic_transport="serial")
    )
    assert empty.status()["configured"] is False
    ready = ArcMeshtasticBridge(
        lambda: RepeaterConfig(
            arc_meshtastic_enabled=True,
            arc_meshtastic_transport="serial",
            arc_meshtastic_serial_port="/dev/ttyUSB0",
        )
    )
    assert ready.status()["configured"] is True
    assert ready.status()["connected"] is False


def test_arc_module_nests_meshtastic_status():
    mod = ArcModule(
        lambda: RepeaterConfig(arc_meshtastic_enabled=True, arc_meshtastic_host="127.0.0.1")
    )
    status = mod.status()
    assert "meshtastic" in status
    assert status["meshtastic"]["enabled"] is True
    assert mod.meshtastic_status()["phase"] == 1
