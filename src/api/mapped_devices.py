"""Whether device nodes the container was given at start are still there (#451, #459).

Docker maps specific paths into the core (the repeater's PTT interface, the linked radio's
interface, the Pi's GPIO chip, serial adapters). After USB re-enumeration the host may have
moved on, but the core still holds the old mount until it restarts. These checks only read the
filesystem; they never open a device or touch PTT.
"""
from __future__ import annotations

import os
import stat
from typing import Callable, Optional

_ROLE_LABELS = {
    "repeater_ptt": "the repeater's PTT interface",
    "link_radio_interface": "the linked radio's USB interface",
    "gpio_chip": "the Pi's GPIO chip",
    "serial_port": "a serial port",
}


def _default_ischr(path: str) -> bool:
    try:
        return stat.S_ISCHR(os.stat(path).st_mode)
    except OSError:
        return False


def _path_is_device(path: str, exists: Callable[[str], bool], ischr: Callable[[str], bool]) -> bool:
    return exists(path) and ischr(path)


def configured_mapped_paths(env: Optional[dict] = None) -> list[tuple[str, str]]:
    """``(role, path)`` for each node Docker mapped into the core and named in the environment."""
    env = os.environ if env is None else env
    out: list[tuple[str, str]] = []
    ptt = (env.get("MOREOPENREPEATER_CM108_HIDRAW") or "").strip() or "auto"
    if ptt not in ("off", "auto"):
        out.append(("repeater_ptt", ptt))
    link = (env.get("MOREOPENREPEATER_LINK_CM108_HIDRAW") or "").strip() or "auto"
    if link not in ("off", "auto"):
        out.append(("link_radio_interface", link))
    chip = (env.get("MOR_GPIOCHIP") or "").strip()
    if chip:
        out.append(("gpio_chip", chip))
    # When setup passes serial adapters through the environment (optional compose.serial).
    serials = (env.get("MOR_SERIAL_DEVICES") or "").strip()
    if serials:
        for path in serials.split():
            if path:
                out.append(("serial_port", path))
    return out


def missing_device_hint(role: str, path: str) -> str:
    label = _ROLE_LABELS.get(role, "a mapped device")
    return (
        f"{label.capitalize()} was mapped at {path}, but that device node is not there now "
        "(USB may have dropped and come back under another name). Restart the core after USB settles, "
        "or run ./setup.sh again on the Pi if the stable name no longer points at the interface."
    )


def snapshot(
    env: Optional[dict] = None,
    *,
    exists: Callable[[str], bool] = os.path.exists,
    ischr: Callable[[str], bool] = _default_ischr,
) -> dict:
    devices = [
        {"role": role, "path": path, "present": _path_is_device(path, exists, ischr)}
        for role, path in configured_mapped_paths(env)
    ]
    missing = [entry for entry in devices if not entry["present"]]
    return {
        "devices": devices,
        "missing_count": len(missing),
        "hints": [missing_device_hint(entry["role"], entry["path"]) for entry in missing],
    }


class MappedDeviceList:
    """What the core sees of its mapped device nodes, for the API and health checks."""

    def __init__(
        self,
        env: Optional[dict] = None,
        exists: Callable[[str], bool] = os.path.exists,
        ischr: Callable[[str], bool] = _default_ischr,
    ) -> None:
        self._env = env
        self._exists = exists
        self._ischr = ischr

    def status(self) -> dict:
        return snapshot(self._env, exists=self._exists, ischr=self._ischr)