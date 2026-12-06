"""Meshtastic telemetry bridge phase 2 — TCP client into local status."""
from __future__ import annotations

import time

from api.arc_meshtastic_bridge import ArcMeshtasticBridge, snapshot_from_node
from api.arc_module import ArcModule
from controller.config import RepeaterConfig


class _FakeIface:
    def __init__(self, node: dict):
        self.node = node
        self.closed = False

    def getMyNodeInfo(self):
        return self.node

    def close(self):
        self.closed = True


def test_defaults_off_and_not_connected():
    bridge = ArcMeshtasticBridge(lambda: RepeaterConfig())
    status = bridge.status()
    assert status["enabled"] is False
    assert status["phase"] == 3
    assert status["connected"] is False
    assert status["hardware_open"] is False
    assert status["last_telemetry"] is None
    assert status["transport"] == "tcp"
    assert status["port"] == 4403


def test_snapshot_from_node_maps_metrics_and_position():
    snap = snapshot_from_node(
        {
            "user": {"longName": "Repeater Shed"},
            "deviceMetrics": {
                "batteryLevel": 88,
                "voltage": 4.1,
                "channelUtilization": 11.0,
                "airUtilTx": 2.5,
                "uptimeSeconds": 100,
            },
            "position": {"latitudeI": 417100000, "longitudeI": -727200000},
        }
    )
    assert snap["status_text"] == "Repeater Shed"
    assert snap["battery_level"] == 88.0
    assert abs((snap["latitude"] or 0) - 41.71) < 1e-6
    assert abs((snap["longitude"] or 0) - (-72.72)) < 1e-6


def test_tcp_poll_updates_local_status():
    iface = _FakeIface(
        {
            "user": {"shortName": "MOR"},
            "deviceMetrics": {"batteryLevel": 50, "voltage": 3.9},
            "position": {"latitude": 41.7, "longitude": -72.7},
        }
    )

    def factory(**_kwargs):
        return iface

    bridge = ArcMeshtasticBridge(
        lambda: RepeaterConfig(
            arc_meshtastic_enabled=True,
            arc_meshtastic_transport="tcp",
            arc_meshtastic_host="10.0.0.5",
            arc_meshtastic_port=4403,
        ),
        interface_factory=factory,
        poll_seconds=5.0,
        retry_seconds=5.0,
    )
    assert bridge.wanted() is True
    bridge.start()
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline:
            status = bridge.status()
            if status.get("last_telemetry"):
                break
            time.sleep(0.05)
        status = bridge.status()
        assert status["connected"] is True
        assert status["hardware_open"] is True
        assert status["last_telemetry"]["battery_level"] == 50.0
        assert status["last_telemetry"]["status_text"] == "MOR"
        assert status["error"] is None
    finally:
        bridge.stop()
    assert iface.closed is True
    assert bridge.status()["connected"] is False


def test_connect_failure_surfaces_error():
    raised = {"n": 0}

    def boom(**_kwargs):
        raised["n"] += 1
        raise ConnectionError("refused")

    bridge = ArcMeshtasticBridge(
        lambda: RepeaterConfig(
            arc_meshtastic_enabled=True,
            arc_meshtastic_host="127.0.0.1",
        ),
        interface_factory=boom,
        poll_seconds=5.0,
        retry_seconds=5.0,
    )
    bridge.start()
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if bridge.status().get("error"):
                break
            time.sleep(0.05)
        assert "refused" in (bridge.status().get("error") or "")
        assert raised["n"] >= 1
    finally:
        bridge.stop()


def test_arc_module_start_stop_meshtastic():
    iface = _FakeIface({"deviceMetrics": {"batteryLevel": 10}, "user": {}, "position": {}})

    def factory(**_kwargs):
        return iface

    cfg = RepeaterConfig(
        arc_meshtastic_enabled=True,
        arc_meshtastic_host="127.0.0.1",
        arc_meshtastic_port=4403,
    )
    mod = ArcModule(lambda: cfg)
    mod._meshtastic = ArcMeshtasticBridge(lambda: cfg, interface_factory=factory, poll_seconds=5.0)

    import asyncio

    asyncio.run(mod.start_meshtastic())
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if mod.meshtastic_status().get("last_telemetry"):
                break
            time.sleep(0.05)
        assert mod.status()["meshtastic"]["last_telemetry"]["battery_level"] == 10.0
    finally:
        asyncio.run(mod.stop_meshtastic())
