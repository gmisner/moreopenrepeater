"""The controller must not import optional-module config helpers (#221 / #230)."""
from __future__ import annotations

from pathlib import Path


def test_controller_tree_does_not_import_module_config_http():
    root = Path(__file__).resolve().parents[1] / "src" / "controller"
    needle = "modules.config_http"
    for path in root.rglob("*.py"):
        text = path.read_text()
        assert needle not in text, f"{path} must not import {needle}"