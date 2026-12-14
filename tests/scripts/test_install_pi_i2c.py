"""Installer grants I2C bus access for ADS1115 site sensors."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = (ROOT / "scripts" / "install-pi.sh").read_text()


def test_installer_adds_service_user_to_i2c_group():
    assert 'getent group i2c >/dev/null' in INSTALLER
    assert 'usermod -aG i2c "$SERVICE_USER"' in INSTALLER