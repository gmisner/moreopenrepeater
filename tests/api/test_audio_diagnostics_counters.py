"""Persisted glitch and crossing counters survive a simulated core restart."""

import json
from pathlib import Path

import numpy as np

from api.audio_diagnostics_store import AudioDiagnosticsStore
from api.persistence import StateStore
from link_rig import Rig

RATE = 16000
BLOCK = RATE // 50


def _store(path: Path) -> AudioDiagnosticsStore:
    return AudioDiagnosticsStore(StateStore(path))


def test_glitch_and_crossing_counters_survive_restart(tmp_path):
    store_path = tmp_path / "audio-diagnostics-counters.json"
    rig = Rig()
    store = _store(store_path)
    rig.live._diagnostics_store = store
    rig.link._diagnostics_store = store
    store.attach_loop(rig.live._loop)
    store.begin_engine("repeater", rig.live.engine)
    store.begin_engine("linked_radio", rig.link.engine)
    store.begin_bridge(rig.link._repeater_side, rig.link._link_side)

    rig.live.engine._stream.starved_output_blocks = 4
    rig.live.engine.check_glitches()
    rig.link.engine._stream.input_overflows = 2
    rig.link._stage_diagnostics()

    repeater_bridge = rig.link._repeater_side
    assert repeater_bridge is not None
    for _ in range(15):
        repeater_bridge._push_radio(np.zeros(BLOCK, dtype=np.float32))
    rig.link._stage_diagnostics()
    rig.live._diagnostics_store.flush()

    saved = json.loads(store_path.read_text())
    assert saved["repeater"]["starved_output_blocks"] == 4
    assert saved["linked_radio"]["input_overflows"] == 2
    assert saved["crossing"]["repeater_to_link"]["overwritten_blocks"] >= 4

    rig.live.shutdown()
    rig.link.shutdown()

    reloaded = _store(store_path)
    assert reloaded.glitch_counts("repeater", None)["starved_output_blocks"] == 4
    assert reloaded._data["crossing"]["repeater_to_link"]["overwritten_blocks"] >= 4


def test_link_radio_status_uses_persisted_totals_after_new_engines(tmp_path):
    store_path = tmp_path / "audio-diagnostics-counters.json"
    store = _store(store_path)
    store._data["repeater"]["dropped_input_blocks"] = 9
    store._data["linked_radio"]["starved_output_blocks"] = 6
    store._data["crossing"]["link_to_repeater"]["overwritten_blocks"] = 3
    store._data["repeater"]["stream_restarts"] = 2
    store.flush()

    rig = Rig()
    store = _store(store_path)
    rig.live._diagnostics_store = store
    rig.link._diagnostics_store = store
    store.begin_engine("repeater", rig.live.engine)
    store.begin_engine("linked_radio", rig.link.engine)
    store.begin_bridge(rig.link._repeater_side, rig.link._link_side)

    assert rig.live.status()["dropped_input_blocks"] == 9
    assert rig.link.status()["starved_output_blocks"] == 6
    assert rig.live.status()["stream_restarts"] == 2
    crossing = rig.link.status()["crossing"]
    assert crossing is not None
    assert crossing["link_to_repeater"]["overwritten_blocks"] == 3


def test_stream_restart_count_is_persisted(tmp_path):
    store_path = tmp_path / "audio-diagnostics-counters.json"
    rig = Rig()
    rig.live._diagnostics_store = _store(store_path)
    rig.link._diagnostics_store = rig.live._diagnostics_store

    rig.live._diagnostics_store.note_stream_restart("repeater")
    rig.live._diagnostics_store.note_stream_restart("repeater")
    rig.live._diagnostics_store.flush()

    again = _store(store_path)
    assert again.stream_restarts("repeater") == 2