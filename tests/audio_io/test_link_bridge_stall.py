"""Speech must survive a late pump between the repeater and the link radio.

Runs the repeater and link processors with no devices, the way api.link_radio
wires them, and stalls the event-loop pump the way a busy Pi does. With the
bridge's default 3-block queue, a stall of 100 ms or more threw away speech.
"""
import numpy as np

from api.link_radio import BRIDGE_RADIO_BLOCKS
from audio_io.patch import LinkAudio
from audio_io.processor import AudioProcessor, ProcessorSettings

RATE = 16000
BLOCK = 320


def speechlike(seconds):
    """Syllable-sized bursts with gaps, so lost blocks show up as holes."""
    t = np.arange(int(seconds * RATE)) / RATE
    gate = (np.sin(2 * np.pi * 3 * t) > -0.2).astype(np.float32)
    return (0.3 * gate * np.sin(2 * np.pi * 700 * t)).astype(np.float32)


def run_bridge(radio_blocks, stall_len, every=50):
    """The pump skips `stall_len` blocks in a row, once every `every` blocks."""
    repeater = AudioProcessor(ProcessorSettings(RATE, cos_source="vox", vox_threshold_db=-40))
    link = AudioProcessor(ProcessorSettings(RATE, cos_source="vox", local_repeat=False))
    repeater_side, link_side = LinkAudio(RATE, radio_blocks), LinkAudio(RATE, radio_blocks)
    repeater.set_port(repeater_side)
    repeater.set_repeating(True)
    repeater.set_ptt(True)
    link.set_link(link_side)
    link.set_repeating(True)
    link.set_ptt(True)
    pad = np.zeros(RATE, dtype=np.float32)
    signal = np.concatenate([pad, speechlike(6.0), pad])
    out = []
    stalled = 0
    moved = 0
    for index, start in enumerate(range(0, len(signal) - BLOCK + 1, BLOCK)):
        repeater.process(signal[start : start + BLOCK])
        out.append(link.process(np.zeros(BLOCK, dtype=np.float32)).out)
        if index % every == 0:
            stalled = stall_len
        if stalled:
            stalled -= 1
            continue
        while (block := repeater_side.take_radio()) is not None:
            link_side.add_phone(block)
            moved += 1
        while (block := link_side.take_radio()) is not None:
            repeater_side.add_phone(block)
    return np.concatenate(out), moved


def test_a_late_pump_does_not_cost_the_link_speech():
    out, moved = run_bridge(BRIDGE_RADIO_BLOCKS, stall_len=8)
    _, everything = run_bridge(100000, stall_len=8)
    assert moved == everything
    assert np.abs(out).max() > 0.2


def test_the_old_three_block_queue_lost_audio_to_the_same_stalls():
    _, moved = run_bridge(3, stall_len=8)
    _, everything = run_bridge(100000, stall_len=8)
    assert everything - moved > 20
