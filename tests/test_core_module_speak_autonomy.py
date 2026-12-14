"""Core must not import module-side speak lab helpers (#230 slice 5)."""
from __future__ import annotations

from pathlib import Path


def test_core_tree_does_not_import_module_speak_http():
    root = Path(__file__).resolve().parents[1] / "src" / "core"
    hits: list[str] = []
    for path in root.rglob("*.py"):
        text = path.read_text()
        if "modules.speak_http" in text or "from modules import speak_http" in text:
            hits.append(str(path.relative_to(root.parent.parent)))
    assert hits == []