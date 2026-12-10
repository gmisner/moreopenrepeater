import dataclasses
import queue
import tempfile
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from api.app import create_app
from api.assets import AudioAssetStore
from api.models.site import LinkRadioStatus
from api.link_radio import STREAM_RECOVER_COOLDOWN, LinkRadio, setup_problem
from api.live_audio import LiveAudio, link_cm108_from_env
from api.service import RepeaterService
from audio_io.engine import AudioEngine
from controller.events import DTMFDigit
from controller.macros import Macro
from controller.state_machine import ANNOUNCING, COURTESY_TONE, IDLE, RECEIVING, RepeaterConfig
from playout.renderer import ClipRenderer

from test_live_audio import FakeCM108, FakeHeader, FakeStream, ImmediateLoop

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


class Rig:
    def __init__(self, config=CONFIG, header=None, cm108=None):
        tmp = Path(tempfile.mkdtemp())
        self.renderer = ClipRenderer(AudioAssetStore(tmp / "audio").path_for, tts=None, sample_rate=RATE)
        self.clock = {"now": 0.0, "mono": 0.0}
        self.service = RepeaterService(config=config, clock=lambda: self.clock["now"], renderer=self.renderer)
        self.header = header or FakeHeader()
        self.engines = []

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

    def step(self, engine, signal):
        """Feed `signal` block by block, moving audio across and updating the link transmitter."""
        out = []
        for start in range(0, len(signal), BLOCK):
            engine.process_one(signal[start : start + BLOCK])
            self.link.pump()
            self.clock["now"] += BLOCK / RATE
            self.link.update(self.clock["now"])
            out.append(drain(engine))
        return np.concatenate(out)


def drain(engine):
    blocks = []
    while True:
        try:
            blocks.append(engine._output.get_nowait().reshape(-1))
        except queue.Empty:
            return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)


def tone(level=0.3, blocks=1, hz=1000.0):
    t = np.arange(BLOCK * blocks) / RATE
    return (level * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def silence(blocks):
    return np.zeros(BLOCK * blocks, dtype=np.float32)


def test_starts_its_own_engine_on_its_own_devices():
    rig = Rig()

    assert rig.link.engine is not None and rig.link.engine.running
    assert rig.link.engine._stream.device == ("Link In", "Link Out")
    assert rig.live.engine._stream.device == ("Repeater In", "Repeater Out")
    assert rig.live.engine.processor._port is not None
    assert rig.link.status()["running"] is True


def test_far_end_keys_the_repeater_and_is_transmitted_with_the_link_courtesy_tone():
    rig = Rig()
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(repeater)

    rig.step(link_engine, tone(blocks=10, hz=700.0))

    assert rig.link.receiving
    assert rig.service.controller.state == RECEIVING
    assert rig.service.ptt_active
    out = rig.step(repeater, silence(10))
    assert np.abs(out).max() > 0.1  # the far end's audio, out the repeater's transmitter

    rig.step(link_engine, silence(30))

    assert not rig.link.receiving
    assert rig.service.controller.state == COURTESY_TONE
    assert rig.service.last_clip == "courtesy_tone_link"


def test_local_user_is_sent_out_the_link_radio_and_it_unkeys_after():
    rig = Rig()
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)

    rig.step(repeater, tone(blocks=10))

    assert rig.service.controller.state == RECEIVING
    assert rig.link.controller.ptt and rig.link.engine.processor._ptt
    out = rig.step(link_engine, silence(10))
    assert np.abs(out).max() > 0.1
    assert link_engine.transmitting

    rig.step(repeater, silence(60))
    assert not rig.link.controller.ptt
    rig.step(link_engine, silence(5))
    assert not link_engine.transmitting


def test_announcement_marked_for_linked_radio_plays_on_the_link_tx():
    rig = Rig()
    rig.service.link_radio_play = rig.link.play_clip
    drain(rig.link.engine)

    # Seed the processor clip queue the way play_clip would after a render.
    samples = np.full(BLOCK * 5, 0.2, dtype=np.float32)
    key = rig.renderer._cache_key("tts:net on the link", rig.service.config)
    rig.renderer._cache[key] = samples
    rig.service.queue_announcement("tts:net on the link", on_linked_radio=True)
    rig.service.tick()

    assert rig.service.controller.state == ANNOUNCING
    assert rig.link.controller.id_owed
    out = rig.step(rig.link.engine, silence(5))
    assert np.abs(out).max() > 0.05


def test_id_on_linked_radio_disables_link_auto_id():
    """Main station ID already covers the Digirig TX; a second schedule doubles the rate."""
    rig = Rig()
    assert rig.link.controller.settings.auto_id

    rig.service.update_config(id_on_linked_radio=True)

    assert not rig.link.controller.settings.auto_id
    rig.link.play_clip("id")
    assert not rig.link.controller.id_owed


def test_announcement_on_linked_radio_skips_while_far_end_is_keyed():
    rig = Rig()
    rig.service.link_radio_play = rig.link.play_clip
    drain(rig.link.engine)
    rig.link.receiving = True

    samples = np.full(BLOCK * 5, 0.2, dtype=np.float32)
    key = rig.renderer._cache_key("tts:quiet on link", rig.service.config)
    rig.renderer._cache[key] = samples
    rig.service.queue_announcement("tts:quiet on link", on_linked_radio=True)
    rig.service.tick()

    out = rig.step(rig.link.engine, silence(5))
    assert np.abs(out).max() < 0.01
    assert not rig.link.controller.id_owed


def test_status_proves_the_voice_reached_the_link_transmitter():
    rig = Rig()
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)
    before = rig.link.status()
    assert before["bridge_audio_ms"] == 0 and before["tx_audio_ms"] == 0

    rig.step(repeater, tone(blocks=50))
    rig.step(link_engine, silence(50))

    after = rig.link.status()
    assert after["bridge_audio_ms"] >= 400  # the voice left the repeater for the link
    assert after["tx_keyed_ms"] > 0
    assert after["tx_audio_ms"] >= 400  # and it went into a link key-up (voice only, not the link's own tone)
    assert after["tx_peak_db"] > -20


def test_a_keyed_link_with_no_voice_counts_keyed_time_but_no_audio():
    rig = Rig()
    link_engine = rig.link.engine
    drain(link_engine)
    link_engine.processor.set_ptt(True)  # keyed, nothing to send
    rig.step(link_engine, silence(50))

    status = rig.link.status()
    assert status["tx_keyed_ms"] > 500
    assert status["tx_audio_ms"] == 0


def test_the_link_tone_is_not_counted_as_voice_but_is_audible_on_the_output():
    config = dataclasses.replace(CONFIG, link_radio_tx_ctcss_hz=131.8, link_radio_tx_ctcss_level_db=-20)
    rig = Rig(config)
    link_engine = rig.link.engine
    drain(link_engine)
    link_engine.processor.set_ptt(True)  # keyed with nothing offered: only the tone goes out
    out = rig.step(link_engine, silence(50))
    link_engine.processor.set_ptt(False)
    rig.step(link_engine, silence(5))

    assert np.abs(out).max() > 0.01  # negative control: the tone really is on the transmitter's output
    status = rig.link.status()
    assert status["tx_peak_db"] > -30  # so the mixed output peak sees it
    assert status["tx_audio_ms"] == 0
    assert status["last_keyup"]["audio_ms"] == 0 and status["last_keyup"]["keyed_ms"] > 500
    assert status["keyups"][0]["voice_ms"] == 0 and status["keyups"][0]["result"] == "no_voice"


def test_a_local_user_keys_the_link_and_the_voice_that_went_in_is_counted():
    rig = Rig()
    rig.link._monotonic = lambda: rig.clock["now"]  # the rig only moves its own clock
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)

    rig.step(repeater, tone(level=0.5, blocks=25))
    rig.step(link_engine, silence(10))  # the link engine keys its transmitter
    rig.step(repeater, silence(60))
    rig.step(link_engine, silence(10))  # and unkeys it

    [keyup] = rig.link.status()["keyups"]
    assert keyup["id"] == 1 and keyup["in_progress"] is False
    assert keyup["result"] == "voice"
    assert 400 <= keyup["voice_ms"] <= 600  # 25 blocks of 20 ms went in
    assert -8.0 < keyup["peak_db"] < -5.0  # a 0.5 sine peaks at about -6 dB
    assert keyup["keyed_ms"] >= keyup["voice_ms"]


def test_a_key_up_with_only_the_link_tone_counts_no_voice():
    config = dataclasses.replace(CONFIG, link_radio_tx_ctcss_hz=131.8, link_radio_tx_ctcss_level_db=-20)
    rig = Rig(config)
    rig.link._monotonic = lambda: rig.clock["now"]
    link_engine = rig.link.engine
    drain(link_engine)

    link_engine.processor.set_ptt(True)  # keyed with nothing offered: the tone alone goes out
    out = rig.step(link_engine, silence(40))
    assert np.abs(out).max() > 0.01  # the tone really is going out, and still counts as no voice
    link_engine.processor.set_ptt(False)
    rig.step(link_engine, silence(5))

    [keyup] = rig.link.status()["keyups"]
    assert keyup["voice_ms"] == 0 and keyup["result"] == "no_voice"
    assert keyup["peak_db"] == -120.0 and keyup["keyed_ms"] > 0


def test_the_endpoint_model_declares_every_status_field():
    """The route filters through LinkRadioStatus: a key it lacks is silently dropped from the HTTP response."""
    rig = Rig()
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)
    rig.step(repeater, tone(blocks=50))
    rig.step(link_engine, silence(50))

    status = rig.link.status()
    assert status["last_keyup"] is not None  # so the nested shape is checked too
    model = LinkRadioStatus(**status)
    dumped = model.model_dump()
    assert set(status) <= set(LinkRadioStatus.model_fields)
    assert dumped["tx_audio_ms"] == status["tx_audio_ms"] > 0
    assert dumped["last_keyup"]["audio_ms"] == status["last_keyup"]["audio_ms"]
    assert status["keyups"] and dumped["keyups"] == status["keyups"]
    assert dumped["utc_offset_minutes"] == status["utc_offset_minutes"]


def test_status_endpoint_carries_the_proof_counters_even_when_the_link_is_off():
    status = TestClient(create_app()).get("/api/link-radio").json()
    assert status["tx_audio_ms"] == 0 and status["bridge_audio_ms"] == 0 and status["last_keyup"] is None
    assert status["keyups"] == [] and isinstance(status["utc_offset_minutes"], int)


def test_the_endpoint_returns_the_key_up_history():
    """FastAPI drops anything the response model does not declare, so read it through the real route."""
    rig = Rig()
    rig.link._monotonic = lambda: rig.clock["now"]
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)
    rig.step(repeater, tone(level=0.5, blocks=25))
    rig.step(link_engine, silence(10))
    rig.step(repeater, silence(60))
    rig.step(link_engine, silence(10))

    body = TestClient(create_app(link_radio=rig.link)).get("/api/link-radio").json()
    [keyup] = body["keyups"]
    assert keyup["result"] == "voice" and keyup["voice_ms"] >= 400 and keyup["id"] == 1
    assert set(keyup) == {"id", "started_at", "keyed_ms", "voice_ms", "peak_db", "in_progress", "result"}
    assert isinstance(body["utc_offset_minutes"], int)
    assert body["last_keyup"]["audio_ms"] == keyup["voice_ms"]


def test_last_keyup_says_what_the_latest_key_up_sent():
    rig = Rig()
    link_engine, repeater = rig.link.engine, rig.live.engine
    drain(link_engine)
    assert rig.link.status()["last_keyup"] is None

    rig.step(repeater, tone(blocks=50))
    rig.step(link_engine, silence(50))
    during = rig.link.status()["last_keyup"]
    assert during["in_progress"] and during["audio_ms"] >= 400

    rig.step(repeater, silence(100))
    rig.step(link_engine, silence(50))
    status = rig.link.status()
    done = status["last_keyup"]
    assert not done["in_progress"]
    # audio_ms is voice offered to the link, which can include a block or two offered just before it keyed
    assert done["audio_ms"] >= 400 and done["peak_db"] > -20 and done["keyed_ms"] + 100 >= done["audio_ms"]
    assert status["tx_key_count"] == 1


def test_last_keyup_of_a_carrier_with_no_voice_has_no_audio():
    rig = Rig()
    link_engine = rig.link.engine
    drain(link_engine)
    link_engine.processor.set_ptt(True)
    rig.step(link_engine, silence(50))
    link_engine.processor.set_ptt(False)
    rig.step(link_engine, silence(50))

    done = rig.link.status()["last_keyup"]
    assert done["keyed_ms"] > 500 and done["audio_ms"] == 0 and done["peak_db"] < -50


def test_the_far_end_is_not_sent_back_out_the_link():
    rig = Rig()

    rig.step(rig.link.engine, tone(blocks=10, hz=700.0))
    rig.step(rig.live.engine, silence(10))

    assert rig.service.controller.state == RECEIVING
    assert not rig.live.repeating_voice
    assert not rig.link.controller.ptt


def test_link_ptt_and_cos_on_header_pins():
    config = dataclasses.replace(CONFIG, link_radio_cos="gpio", link_radio_cos_polarity="high", link_radio_ptt="gpio")
    rig = Rig(config)

    cos, ptt = rig.header.pins[23], rig.header.pins[24]
    assert not cos.output and not cos.active_low
    assert ptt.output and not ptt.active_low

    cos.active = True
    rig.link.engine.processor.set_external_cos(True)  # what the engine's COS poller does with cos.read()
    rig.step(rig.link.engine, silence(2))
    assert rig.link.receiving

    rig.service.update_config(link_radio_enabled=False)
    assert cos.closed and ptt.closed
    assert rig.link.engine is None
    assert not rig.link.receiving
    assert rig.service.controller.state in (COURTESY_TONE, IDLE)


def test_second_cm108_keys_the_link_radio():
    cm108 = FakeCM108()
    rig = Rig(dataclasses.replace(CONFIG, link_radio_ptt="cm108"), cm108=cm108)

    rig.step(rig.live.engine, tone(blocks=10))
    rig.step(rig.link.engine, silence(2))

    assert cm108.ptt[-1] is True


def test_settings_it_refuses():
    assert "live audio" in setup_problem(dataclasses.replace(CONFIG, audio_enabled=False), None)
    assert "own input" in setup_problem(dataclasses.replace(CONFIG, link_radio_input_device="Repeater In"), None)
    assert "own output" in setup_problem(dataclasses.replace(CONFIG, link_radio_output_device="Repeater Out"), None)
    monitor = dataclasses.replace(CONFIG, monitor_enabled=True, monitor_input_device="Link In")
    assert "monitor" in setup_problem(monitor, None)
    pins = dataclasses.replace(CONFIG, ptt_output="gpio", ptt_gpio_pin=24, link_radio_ptt="gpio", link_radio_ptt_gpio_pin=24)
    assert "repeater's PTT" in setup_problem(pins, None)
    same = dataclasses.replace(
        CONFIG, link_radio_cos="gpio", link_radio_ptt="gpio", link_radio_cos_gpio_pin=5, link_radio_ptt_gpio_pin=5
    )
    assert "both use GPIO5" in setup_problem(same, None)
    assert "second CM108" in setup_problem(dataclasses.replace(CONFIG, link_radio_ptt="cm108"), None)
    assert setup_problem(CONFIG, None) is None


def test_a_problem_shows_as_the_error_and_nothing_starts():
    rig = Rig(dataclasses.replace(CONFIG, link_radio_input_device="Repeater In"))

    assert rig.link.engine is None
    assert "own input" in rig.link.status()["error"]
    assert rig.live.engine.processor._port is None


def test_level_settings_apply_without_a_restart():
    rig = Rig()
    engine = rig.link.engine

    rig.service.update_config(
        link_radio_vox_threshold_db=-45.0,
        link_radio_tx_gain_db=-3.0,
        link_radio_tx_ctcss_hz=100.0,
        link_radio_tx_ctcss_level_db=-12.0,
    )

    assert rig.link.engine is engine
    assert engine.processor.settings.vox_threshold_db == -45.0
    assert engine.processor.settings.tx_ctcss_hz == 100.0
    assert engine.processor.settings.tx_ctcss_level_db == -12.0


def test_repeater_restart_keeps_the_link_attached():
    rig = Rig()

    rig.service.update_config(audio_output_device="Other Out")

    assert rig.live.engine.processor._port is not None


def test_dtmf_macros_turn_the_link_radio_on_and_off():
    rig = Rig()
    rig.service.add_macro(Macro(pattern="*50", description="", action="link_radio_off"))
    rig.service.add_macro(Macro(pattern="*51", description="", action="link_radio_on"))

    for digit in "*50":
        rig.service.handle_audio_events([DTMFDigit(digit=digit)])
    rig.clock["now"] += 5
    rig.service.tick()
    assert not rig.service.config.link_radio_enabled
    assert rig.link.engine is None

    for digit in "*51":
        rig.service.handle_audio_events([DTMFDigit(digit=digit)])
    rig.clock["now"] += 5
    rig.service.tick()
    assert rig.service.config.link_radio_enabled
    assert rig.link.engine is not None


def test_link_cm108_skips_the_repeaters_interface(monkeypatch):
    opened = []

    class FakeDevice:
        def __init__(self, path):
            self.path = path
            opened.append(path)

        def write_report(self, report):
            pass

    monkeypatch.setattr("api.live_audio.LinuxHidrawDevice", FakeDevice)
    found = [{"path": "/dev/hidraw0", "name": "a"}, {"path": "/dev/hidraw1", "name": "b"}]

    class Repeater:
        device = FakeDevice("/dev/hidraw0")

    opened.clear()
    interface = link_cm108_from_env({}, Repeater(), find=lambda: found)
    assert interface.device.path == "/dev/hidraw1"
    assert link_cm108_from_env({}, None, find=lambda: found).device.path == "/dev/hidraw0"
    assert link_cm108_from_env({}, Repeater(), find=lambda: found[:1]) is None
    assert link_cm108_from_env({"MOREOPENREPEATER_LINK_CM108_HIDRAW": "off"}, None, find=lambda: found) is None
    assert link_cm108_from_env({"MOREOPENREPEATER_LINK_CM108_HIDRAW": "/dev/hidraw7"}, None).device.path == "/dev/hidraw7"


def test_status_endpoint_and_clearing_the_tone():
    client = TestClient(create_app())

    status = client.get("/api/link-radio").json()
    assert status["enabled"] is False and status["running"] is False

    assert client.put("/api/config", json={"link_radio_tx_ctcss_hz": 100.0}).json()["link_radio_tx_ctcss_hz"] == 100.0
    assert client.put("/api/config", json={"clear_link_radio_tx_ctcss_hz": True}).json()["link_radio_tx_ctcss_hz"] is None


def test_a_radio_keyed_by_its_own_vox_needs_no_ptt_line():
    rig = Rig(dataclasses.replace(CONFIG, link_radio_ptt="none"))

    assert rig.link.engine is not None and rig.link.engine._ptt_output is None
    assert rig.header.pins == {}


def test_link_radio_gets_its_own_tail_and_delay_and_the_repeaters_dtmf_muting():
    rig = Rig(dataclasses.replace(CONFIG, link_radio_tx_delay_ms=80.0, dtmf_mute=False))
    settings = rig.link.engine.processor.settings
    assert (settings.tx_delay_ms, settings.dtmf_mute) == (80.0, False)

    rig.service.update_config(link_radio_squelch_tail_ms=100.0, dtmf_mute=True)

    assert settings.squelch_tail_ms == 100.0 and settings.dtmf_mute is True


def test_dead_link_stream_restarts_the_engine():
    rig = Rig()
    first = rig.link.engine
    assert first is rig.engines[1] and first.running
    rig.link._recover_engine()
    assert rig.link.engine is rig.engines[2]
    assert first.running is False
    assert rig.link.engine.running is True
    assert rig.link.status()["error"] is None


def test_link_stream_recover_cooldown_stops_without_restarting():
    rig = Rig()
    rig.link._recover_engine()
    assert rig.link.engine is rig.engines[2] and rig.link.status()["error"] is None

    rig.clock["mono"] += 1.0
    rig.link._recover_engine()
    assert rig.link.engine is None
    assert rig.engines[2].running is False
    assert rig.link.status()["error"] == "linked radio audio stream died (USB unplug or device reset)"

    rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
    rig.link._recover_engine()
    assert rig.link.engine is rig.engines[3]
    assert rig.link.engine.running is True
    assert rig.link.status()["error"] is None


def test_a_linked_radio_that_would_not_open_is_tried_again_after_the_wait(monkeypatch):
    rig = Rig()
    real_start = FakeStream.start
    monkeypatch.setattr(FakeStream, "start", lambda self: (_ for _ in ()).throw(RuntimeError("card is not there")))
    rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
    rig.link._recover_engine()
    assert rig.link.engine is None and "couldn't open" in rig.link.status()["error"]

    rig.link._retry_if_due()  # too soon
    assert rig.link.engine is None

    monkeypatch.setattr(FakeStream, "start", real_start)  # the card is back
    rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
    rig.link._retry_if_due()
    assert rig.link.engine is not None and rig.link.engine.running
    assert rig.link.status()["error"] is None
    rig.clock["mono"] += 10 * STREAM_RECOVER_COOLDOWN
    rig.link._retry_if_due()  # nothing more to do
    assert rig.link.engine is rig.engines[-1]


def test_a_failed_reopen_keeps_trying_until_the_card_returns(monkeypatch):
    rig = Rig()
    monkeypatch.setattr(FakeStream, "start", lambda self: (_ for _ in ()).throw(RuntimeError("card is not there")))
    rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
    rig.link._recover_engine()
    for _ in range(3):
        rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
        rig.link._retry_if_due()
        assert rig.link.engine is None
        assert rig.link._retry_at is not None


def test_turning_the_linked_radio_off_cancels_the_retry(monkeypatch):
    rig = Rig()
    monkeypatch.setattr(FakeStream, "start", lambda self: (_ for _ in ()).throw(RuntimeError("card is not there")))
    rig.clock["mono"] += STREAM_RECOVER_COOLDOWN
    rig.link._recover_engine()
    assert rig.link._retry_at is not None
    rig.service.update_config(link_radio_enabled=False)
    assert rig.link._retry_at is None
