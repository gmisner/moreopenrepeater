"""One rig for tests that run the repeater and the linked radio together (issue #470).

Two mistakes were made more than once when people rebuilt this ad hoc:

* the service was never ticked, so the kerchunk timer never fired and nothing was repeated;
* the repeater engine's output was drained when the link engine's was meant.

So `step` always feeds BOTH engines (silence to the one that is not being driven), pumps audio across, ticks the
service and updates the link transmitter on every block. Each engine's output is collected as it is produced and
read back with `drain_link()` or `drain_repeater()`, so the wrong engine cannot be drained by accident.
"""

import dataclasses
import queue
import tempfile
from pathlib import Path

import numpy as np

from api.assets import AudioAssetStore
from api.link_radio import LinkRadio
from api.live_audio import LiveAudio
from api.service import RepeaterService
from audio_io.engine import AudioEngine
from controller.state_machine import RepeaterConfig
from playout.renderer import ClipRenderer

from test_live_audio import FakeHeader, FakeStream, ImmediateLoop

RATE = 16000
BLOCK = RATE // 50

CONFIG = RepeaterConfig(
    callsign="W1AW",
    audio_enabled=True,
    audio_input_device="Repeater In",
    audio_output_device="Repeater Out",
    vox_threshold_db=-30,
    vox_hold=0.1,
    link_radio_enabled=True,
    link_radio_input_device="Link In",
    link_radio_output_device="Link Out",
    link_radio_vox_threshold_db=-30,
    link_radio_courtesy_tone=False,
)


def field_config(**changes):
    """The settings W3VPJ runs in the field, on top of the test station: kerchunk filter, hot VOX, a link tone."""
    return dataclasses.replace(
        CONFIG,
        kerchunk_delay=0.15,
        vox_threshold_db=-12,
        vox_hold=1.0,
        link_radio_tx_ctcss_hz=131.8,
        link_radio_tx_ctcss_level_db=-20,
        link_radio_tx_delay_ms=1.0,
        **changes,
    )


class Rig:
    def __init__(self, config=CONFIG, header=None, cm108=None):
        tmp = Path(tempfile.mkdtemp())
        self.renderer = ClipRenderer(AudioAssetStore(tmp / "audio").path_for, tts=None, sample_rate=RATE)
        self.clock = {"now": 0.0, "mono": 0.0}
        self.service = RepeaterService(config=config, clock=lambda: self.clock["now"], renderer=self.renderer)
        self.header = header or FakeHeader()
        self.engines = []
        self._heard = {"link": [], "repeater": []}

        def engine_factory(*args, **kwargs):
            self.engines.append(AudioEngine(*args, stream_factory=FakeStream, **kwargs))
            return self.engines[-1]

        self.live = LiveAudio(self.service, self.renderer, engine_factory=engine_factory, open_pin=self.header.open)
        self.live.attach(ImmediateLoop())
        self.link = LinkRadio(
            self.service,
            self.renderer,
            sending=lambda: self.live.repeating_voice,
            attach_port=self.live.set_port,
            find_cm108=lambda: cm108,
            engine_factory=engine_factory,
            open_pin=self.header.open,
            clock=lambda: self.clock["now"],
            monotonic=lambda: self.clock["mono"],
        )
        self.link.attach(ImmediateLoop())

    def _engines(self):
        return {"link": self.link.engine, "repeater": self.live.engine}

    def step(self, engine, signal):
        """Feed `signal` to `engine` block by block and return what that engine sent out meanwhile.

        The other engine is fed silence for the same blocks, and the service is ticked every block, so timers
        (kerchunk, hang, ID) fire and audio moves across as it does on the Pi.
        """
        role = "link" if engine is self.link.engine else "repeater"
        first = len(self._heard[role])
        for start in range(0, len(signal), BLOCK):
            block = signal[start : start + BLOCK]
            for name, each in self._engines().items():
                if each is not None:
                    each.process_one(block if each is engine else np.zeros(BLOCK, dtype=np.float32))
                    self._heard[name].append(_drain_queue(each))
            self.link.pump()
            self.clock["now"] += BLOCK / RATE
            self.service.tick()
            self.link.update(self.clock["now"])
        return _join(self._heard[role][first:])

    def step_link(self, signal):
        """The far end's radio is heard on the link input for `signal`."""
        return self.step(self.link.engine, signal)

    def step_repeater(self, signal):
        """A local user is heard on the repeater input for `signal`."""
        return self.step(self.live.engine, signal)

    def drain_link(self):
        """Everything the LINK radio's transmitter sent since the last drain."""
        return self._drain("link")

    def drain_repeater(self):
        """Everything the REPEATER's transmitter sent since the last drain."""
        return self._drain("repeater")

    def _drain(self, role):
        engine = self._engines()[role]
        if engine is not None:
            self._heard[role].append(_drain_queue(engine))
        heard, self._heard[role] = self._heard[role], []
        return _join(heard)


def _drain_queue(engine):
    blocks = []
    while True:
        try:
            blocks.append(engine._output.get_nowait().reshape(-1))
        except queue.Empty:
            return _join(blocks)


def _join(blocks):
    return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)


def tone(level=0.3, blocks=1, hz=1000.0):
    t = np.arange(BLOCK * blocks) / RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def silence(blocks):
    return np.zeros(BLOCK * blocks, dtype=np.float32)
