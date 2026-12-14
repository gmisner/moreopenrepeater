import tempfile
from pathlib import Path

import numpy as np

from api.assets import AudioAssetStore
from api.service import RepeaterService
from audio_io.processor import AudioProcessor, ProcessorSettings
from controller.state_machine import IDLE, RECEIVING, RepeaterConfig
from dsp.goertzel import ctcss_tone
from playout.renderer import ClipRenderer

RATE = 16000
BLOCK = 320
WINDOW_BLOCKS = (RATE // BLOCK) * 5 + 10


def tone(level=0.3, blocks=1, hz=1000.0):
    t = np.arange(BLOCK * blocks) / RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def _service(config: RepeaterConfig) -> RepeaterService:
    tmp = Path(tempfile.mkdtemp())
    renderer = ClipRenderer(AudioAssetStore(tmp / "audio").path_for, tts=None, sample_rate=RATE)
    return RepeaterService(config=config, clock=lambda: 0.0, renderer=renderer)


def _run(service: RepeaterService, processor: AudioProcessor, signal: np.ndarray) -> None:
    for start in range(0, len(signal), BLOCK):
        result = processor.process(signal[start : start + BLOCK])
        if result.events:
            service.handle_audio_events(result.events)


def _processor(**settings) -> AudioProcessor:
    return AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-30, vox_hold=0.1, **settings))


def _carrier_with_ctcss(tone_hz: float, *, voice_hz: float = 800.0, blocks: int = WINDOW_BLOCKS):
    voice = tone(hz=voice_hz, blocks=blocks)
    ctcss = ctcss_tone(tone_hz, RATE, len(voice), amplitude=0.2).astype(np.float32)
    return voice + ctcss


def test_access_denied_event_includes_measured_tone_strength(structured_events):
    config = RepeaterConfig(callsign="W1AW", require_ctcss_hz=131.8, kerchunk_delay=0.0)
    service = _service(config)
    processor = _processor(require_ctcss_hz=131.8)
    _run(service, processor, tone(hz=440.0, blocks=WINDOW_BLOCKS))
    _run(service, processor, tone(level=0.0, blocks=20))

    denied = structured_events.named("receiver.access_denied")
    assert len(denied) == 1
    assert service.controller.state == IDLE
    ctx = denied[0].context
    assert ctx["require_ctcss_hz"] == 131.8
    assert ctx.get("required_tone_magnitude") is not None
    assert ctx["required_tone_magnitude"] < 0.1


def test_opening_records_required_tone_strength_when_carrier_drops():
    config = RepeaterConfig(callsign="W1AW", require_ctcss_hz=131.8, kerchunk_delay=0.0)
    service = _service(config)
    processor = _processor(require_ctcss_hz=131.8)
    openings = []
    processor.on_opening = openings.append
    _run(service, processor, _carrier_with_ctcss(131.8))
    assert service.controller.state == RECEIVING
    _run(service, processor, tone(level=0.0, blocks=30))

    opening = openings[0]
    assert opening.required_tone_hz == 131.8
    assert opening.required_tone_magnitude_peak is not None
    assert opening.required_tone_magnitude_peak > 0.1


def test_wrong_ctcss_tone_does_not_open_the_repeater():
    config = RepeaterConfig(callsign="W1AW", require_ctcss_hz=100.0, kerchunk_delay=0.0)
    service = _service(config)
    processor = _processor(require_ctcss_hz=100.0)
    _run(service, processor, _carrier_with_ctcss(146.2))
    assert service.controller.state == IDLE


def test_processor_logs_access_denied_only_once_per_carrier(structured_events):
    config = RepeaterConfig(callsign="W1AW", require_ctcss_hz=131.8, kerchunk_delay=0.0)
    service = _service(config)
    processor = _processor(require_ctcss_hz=131.8)
    signal = np.concatenate([tone(hz=440.0, blocks=WINDOW_BLOCKS), tone(level=0.0, blocks=40)])
    _run(service, processor, signal)
    assert sum(1 for _ in structured_events.named("receiver.access_denied")) == 1
