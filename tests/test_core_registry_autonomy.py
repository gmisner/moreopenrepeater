"""Core repeating must not depend on the optional module registry."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_controller_tree_never_imports_module_registry():
    controller = ROOT / "src" / "controller"
    needles = ("module_registry", "api.module_registry", "/api/modules/announce")
    for path in controller.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            assert needle not in text, f"{path.relative_to(ROOT)} mentions {needle!r}"
