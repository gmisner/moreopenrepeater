import threading
import time

from audio_io.engine import AudioEngine
from audio_io.processor import AudioProcessor, ProcessorSettings

RATE = 16000
BLOCK = 320


class FakeStream:
    def __init__(self, sample_rate, block_size, input_queue, output_queue, device):
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.input_queue = input_queue
        self.output_queue = output_queue
        self.device = device
        self.started = False
        self.active = False
        self.dropped_input_blocks = 0
        self.starved_output_blocks = 0

    def start(self):
        self.started = True
        self.active = True

    def stop(self):
        self.started = False
        self.active = False


def test_pulse_ptt_keys_then_releases():
    events = []
    ptt = []

    def factory(**kw):
        return FakeStream(**kw)

    engine = AudioEngine(
        AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-30, vox_attack=0.02)),
        BLOCK,
        on_events=events.extend,
        ptt_output=ptt.append,
        stream_factory=factory,
    )
    engine.start()
    try:
        engine.pulse_ptt(0.05)
    finally:
        engine.stop()

    assert ptt[:2] == [True, False]
    assert engine.transmitting is False


def test_pulse_ptt_requires_an_output():
    engine = AudioEngine(
        AudioProcessor(ProcessorSettings(RATE)),
        BLOCK,
        on_events=lambda _events: None,
        ptt_output=None,
        stream_factory=lambda **kw: FakeStream(**kw),
    )
    try:
        engine.pulse_ptt(0.05)
        assert False, "expected RuntimeError"
    except RuntimeError as error:
        assert "PTT isn't configured" in str(error)


def test_pulse_ptt_blocks_a_second_call():
    events = []
    ptt = []
    holding = []

    def slow_ptt(active: bool) -> None:
        ptt.append(active)
        if active:
            holding.append(True)
            deadline = time.monotonic() + 0.2
            while time.monotonic() < deadline:
                time.sleep(0.01)

    engine = AudioEngine(
        AudioProcessor(ProcessorSettings(RATE)),
        BLOCK,
        on_events=events.extend,
        ptt_output=slow_ptt,
        stream_factory=lambda **kw: FakeStream(**kw),
    )
    engine.start()
    try:
        errors = []

        def other():
            while not holding:
                time.sleep(0.005)
            try:
                engine.pulse_ptt(0.05)
            except RuntimeError as error:
                errors.append(str(error))

        thread = threading.Thread(target=other)
        thread.start()
        engine.pulse_ptt(0.15)
        thread.join(timeout=2)
        assert errors and "already running" in errors[0]
    finally:
        engine.stop()
