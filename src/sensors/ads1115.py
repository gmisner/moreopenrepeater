"""ADS1115 16-bit ADC over Linux ``/dev/i2c-*`` (no pip deps).

Single-shot reads of AIN0–AIN3 vs GND at ±4.096 V full-scale. Missing bus
or device returns ``None``. No read permission on the bus raises
``PermissionError`` so the dashboard can show an I2C access problem instead of
"missing hardware". Apply scale/offset in the site-sensor service for voltage
dividers and such.
"""
from __future__ import annotations

import errno
import fcntl
import os
import struct
import time
from typing import Optional

I2C_SLAVE = 0x0703
REG_CONVERSION = 0x00
REG_CONFIG = 0x01
# PGA ±4.096 V → 125 µV/LSB; MUX AIN0–3 vs GND; single-shot; 128 SPS.
_PGA_4_096 = 0b001
_MODE_SINGLE = 0b1
_DR_128 = 0b100
_OS_START = 0b1
_COMP_QUE_DISABLE = 0b11
FULL_SCALE_V = 4.096
LSB_V = FULL_SCALE_V / 32768.0

_I2C_PERMISSION_ERRNOS = frozenset({errno.EACCES, errno.EPERM})
# Slave missing or bus absent (Linux uses several errno values for I2C).
_I2C_ABSENT_ERRNOS = frozenset(
    errno for errno in (
        errno.ENOENT,
        errno.ENXIO,
        errno.ENODEV,
        getattr(errno, "EREMOTEIO", None),
        errno.EIO,
    )
    if errno is not None
)


def _config_word(channel: int) -> int:
    mux = 0b100 | (channel & 0b11)  # AINx vs GND
    return (
        (_OS_START << 15)
        | (mux << 12)
        | (_PGA_4_096 << 9)
        | (_MODE_SINGLE << 8)
        | (_DR_128 << 5)
        | _COMP_QUE_DISABLE
    )


def _permission_error(path: str, exc: OSError) -> PermissionError:
    return PermissionError(
        f"Cannot access I2C bus {path}: {exc.strerror}. "
        "Re-run install-pi.sh (or add the moreopenrepeater user to the i2c group) "
        "and restart the service."
    )


def _reraise_if_permission(path: str, exc: OSError) -> None:
    if exc.errno in _I2C_PERMISSION_ERRNOS:
        raise _permission_error(path, exc) from exc


def _absent_on_oserror(exc: OSError) -> bool:
    if exc.errno in _I2C_ABSENT_ERRNOS:
        return True
    if exc.errno in _I2C_PERMISSION_ERRNOS:
        return False
    return True


def read_ads1115_volts(
    channel: int = 0,
    *,
    bus: int = 1,
    address: int = 0x48,
    i2c_path: Optional[str] = None,
) -> Optional[float]:
    """Return the channel voltage, or ``None`` if the bus/device is absent.

    Raises ``PermissionError`` when the I2C device node exists but is not readable.
    """
    if channel < 0 or channel > 3:
        return None
    path = i2c_path or f"/dev/i2c-{bus}"
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError as exc:
        _reraise_if_permission(path, exc)
        return None
    try:
        try:
            fcntl.ioctl(fd, I2C_SLAVE, address)
        except OSError as exc:
            if not _absent_on_oserror(exc):
                raise _permission_error(path, exc) from exc
            return None
        config = _config_word(channel)
        try:
            os.write(fd, bytes([REG_CONFIG, (config >> 8) & 0xFF, config & 0xFF]))
        except OSError as exc:
            if not _absent_on_oserror(exc):
                raise _permission_error(path, exc) from exc
            return None
        # 128 SPS ≈ 8 ms; wait a bit longer for the conversion bit.
        time.sleep(0.012)
        try:
            os.write(fd, bytes([REG_CONVERSION]))
            raw = os.read(fd, 2)
        except OSError as exc:
            if not _absent_on_oserror(exc):
                raise _permission_error(path, exc) from exc
            return None
        if len(raw) != 2:
            return None
        (counts,) = struct.unpack(">h", raw)
        return counts * LSB_V
    finally:
        os.close(fd)