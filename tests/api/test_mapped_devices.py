import os

from api.mapped_devices import MappedDeviceList, configured_mapped_paths, missing_device_hint, snapshot


def test_auto_and_off_paths_are_not_checked():
    env = {
        "MOREOPENREPEATER_CM108_HIDRAW": "auto",
        "MOREOPENREPEATER_LINK_CM108_HIDRAW": "off",
    }
    assert configured_mapped_paths(env) == []


def test_explicit_mapped_paths_are_listed():
    env = {
        "MOREOPENREPEATER_CM108_HIDRAW": "/dev/moreopenrepeater-ptt",
        "MOREOPENREPEATER_LINK_CM108_HIDRAW": "/dev/moreopenrepeater-link",
        "MOR_GPIOCHIP": "/dev/gpiochip0",
    }
    assert configured_mapped_paths(env) == [
        ("repeater_ptt", "/dev/moreopenrepeater-ptt"),
        ("link_radio_interface", "/dev/moreopenrepeater-link"),
        ("gpio_chip", "/dev/gpiochip0"),
    ]


def test_a_missing_node_is_reported(tmp_path, monkeypatch):
    present = tmp_path / "present"
    gone = tmp_path / "gone"
    env = {"MOREOPENREPEATER_CM108_HIDRAW": str(present), "MOREOPENREPEATER_LINK_CM108_HIDRAW": str(gone)}

    def exists(path: str) -> bool:
        return path in {str(present), str(gone)}

    def ischr(path: str) -> bool:
        return path == str(present)

    body = snapshot(env, exists=exists, ischr=ischr)
    assert body["missing_count"] == 1
    assert body["devices"] == [
        {"role": "repeater_ptt", "path": str(present), "present": True},
        {"role": "link_radio_interface", "path": str(gone), "present": False},
    ]
    assert body["hints"] == [missing_device_hint("link_radio_interface", str(gone))]


def test_mapped_device_list_wraps_snapshot(monkeypatch):
    monkeypatch.setitem(os.environ, "MOREOPENREPEATER_CM108_HIDRAW", "/dev/ptt")
    listed = MappedDeviceList(env={"MOREOPENREPEATER_CM108_HIDRAW": "/dev/ptt"}, exists=lambda p: False, ischr=lambda p: True)
    assert listed.status()["missing_count"] == 1


def test_missing_mapped_devices_flow_into_diagnostics_hints():
    from api.audio_diagnostics import audio_diagnostics

    mapped = {
        "devices": [{"role": "repeater_ptt", "path": "/dev/ptt", "present": False}],
        "missing_count": 1,
        "hints": [missing_device_hint("repeater_ptt", "/dev/ptt")],
    }
    body = audio_diagnostics({}, {}, [], controller_state=None, mapped_devices=mapped, now=1.0)
    assert body["meta"]["mapped_devices"][0]["present"] is False
    assert "device node is not there" in body["meta"]["hints"][0]