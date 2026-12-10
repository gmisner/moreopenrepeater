import pytest
import numpy as np

from audio_io.processor import SILENCE_DB, AudioProcessor, ProcessorSettings, level_db
from controller.events import COSChanged, CTCSSChanged, DTMFDigit, ToneBurst
from dsp.goertzel import ctcss_tone, dtmf_tone

RATE = 16000
BLOCK = 320  # 20 ms


def blocks(signal):
    return [signal[i : i + BLOCK] for i in range(0, len(signal) - BLOCK + 1, BLOCK)]


def run(processor, signal):
    results = [processor.process(b) for b in blocks(signal)]
    events = [e for r in results for e in r.events]
    return results, events


def tone(freq, seconds, amplitude=0.3):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds):
    return np.zeros(int(seconds * RATE), dtype=np.float32)


def test_level_db():
    assert level_db(np.zeros(BLOCK)) == SILENCE_DB
    assert round(level_db(np.full(BLOCK, 0.1))) == -20


def test_vox_opens_after_attack_and_closes_after_hold():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-30, vox_attack=0.06, vox_hold=0.4))

    results, events = run(p, np.concatenate([silence(0.2), tone(1000, 1.0), silence(1.0)]))

    cos = [e for e in events if isinstance(e, COSChanged)]
    assert cos == [COSChanged(active=True), COSChanged(active=False)]
    opened = next(i for i, r in enumerate(results) if COSChanged(active=True) in r.events)
    closed = next(i for i, r in enumerate(results) if COSChanged(active=False) in r.events)
    assert opened == 10 + 2  # 200 ms of silence, then 3 blocks (60 ms) of signal
    assert closed - 60 == 19  # tone ends at block 60; closes once 400 ms of quiet has passed


def test_vox_ignores_quiet_noise():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-30))
    noise = (np.random.default_rng(1).standard_normal(RATE) * 0.001).astype(np.float32)

    _, events = run(p, noise)

    assert events == []


def test_ctcss_is_detected_and_can_be_the_carrier_source():
    p = AudioProcessor(ProcessorSettings(RATE, cos_source="ctcss"))
    signal = ctcss_tone(100.0, RATE, int(2.5 * RATE), amplitude=0.1).astype(np.float32)

    _, events = run(p, signal)

    assert CTCSSChanged(tone_hz=100.0) in events
    assert COSChanged(active=True) in events
    assert p.ctcss_hz == 100.0


def test_dtmf_digits_are_reported_while_carrier_is_up():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40))
    digit = dtmf_tone("5", RATE, int(0.2 * RATE)).astype(np.float32)
    signal = np.concatenate([digit, silence(0.1), dtmf_tone("#", RATE, int(0.2 * RATE)).astype(np.float32)])

    _, events = run(p, signal)

    assert [e.digit for e in events if isinstance(e, DTMFDigit)] == ["5", "#"]


def test_vox_waits_longer_for_the_next_dtmf_digit():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, vox_hold=1.0, vox_dtmf_hold=3.0))
    digit = lambda d: dtmf_tone(d, RATE, int(0.2 * RATE)).astype(np.float32)  # noqa: E731

    _, events = run(p, np.concatenate([digit("6"), silence(2.5), digit("4"), silence(2.0)]))

    assert [e.digit for e in events if isinstance(e, DTMFDigit)] == ["6", "4"]
    assert [e for e in events if isinstance(e, COSChanged)] == [COSChanged(active=True)]


def test_after_the_last_digit_vox_closes_once_the_dtmf_hold_passes():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, vox_hold=1.0, vox_dtmf_hold=3.0))

    results, _ = run(p, np.concatenate([dtmf_tone("6", RATE, int(0.2 * RATE)).astype(np.float32), silence(4.0)]))

    closed = next(i for i, r in enumerate(results) if COSChanged(active=False) in r.events)
    assert closed - 10 == 149  # tone ends at block 10; closes once 3 s of quiet has passed


def test_a_pause_after_speech_still_uses_the_normal_hold():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, vox_hold=1.0, vox_dtmf_hold=3.0))
    digit = dtmf_tone("6", RATE, int(0.2 * RATE)).astype(np.float32)

    results, _ = run(p, np.concatenate([digit, tone(400, 1.0), silence(2.0)]))

    closed = next(i for i, r in enumerate(results) if COSChanged(active=False) in r.events)
    assert closed - 60 == 49  # speech ends at block 60; the 1 s hold applies


def test_the_dtmf_hold_never_shortens_a_longer_vox_hold():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, vox_hold=2.0, vox_dtmf_hold=0.5))

    results, _ = run(p, np.concatenate([dtmf_tone("6", RATE, int(0.2 * RATE)).astype(np.float32), silence(3.0)]))

    closed = next(i for i, r in enumerate(results) if COSChanged(active=False) in r.events)
    assert closed - 10 == 99


@pytest.mark.parametrize(
    "digit, row_hz, row_amplitude, col_amplitude",
    [("*", 941, 0.052, 0.032), ("*", 941, 0.011, 0.006), ("1", 697, 0.013, 0.004)],
)
def test_quiet_dtmf_from_a_handheld_is_reported(digit, row_hz, row_amplitude, col_amplitude):
    """Levels measured from a handheld's speaker jack into a CM108 with VOX at -55 dB."""
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-55))
    pair = tone(row_hz, 1.0, amplitude=row_amplitude) + tone(1209, 1.0, amplitude=col_amplitude)

    _, events = run(p, pair)

    assert [e.digit for e in events if isinstance(e, DTMFDigit)] == [digit]


def test_receiver_noise_that_opens_vox_is_not_dtmf():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-55))
    noise = (np.random.default_rng(5).standard_normal(RATE * 5) * 0.003).astype(np.float32)

    _, events = run(p, noise)

    assert COSChanged(active=True) in events
    assert not [e for e in events if isinstance(e, DTMFDigit)]


def test_receive_audio_is_repeated_only_while_keyed_and_repeating():
    p = AudioProcessor(ProcessorSettings(RATE, dtmf_mute=False))
    block = tone(1000, 0.02)

    assert not p.process(block).out.any()
    p.set_ptt(True)
    assert not p.process(block).out.any()  # keyed for hang time, but not repeating
    p.set_repeating(True)
    result = p.process(block)
    assert result.transmitting
    np.testing.assert_allclose(result.out, block, atol=1e-6)


def test_tx_gain_is_applied():
    p = AudioProcessor(ProcessorSettings(RATE, tx_gain_db=-6.0206, dtmf_mute=False))
    p.set_ptt(True)
    p.set_repeating(True)

    out = p.process(np.full(BLOCK, 0.5, dtype=np.float32)).out

    np.testing.assert_allclose(out, 0.25, atol=1e-4)


def test_clip_plays_and_holds_transmit_until_it_finishes():
    p = AudioProcessor(ProcessorSettings(RATE))
    p.play(np.full(BLOCK + 100, 0.2, dtype=np.float32))

    first = p.process(silence(0.02))
    second = p.process(silence(0.02))
    third = p.process(silence(0.02))

    assert first.transmitting and np.allclose(first.out, 0.2)
    assert second.transmitting and np.allclose(second.out[:100], 0.2) and not second.out[100:].any()
    assert not third.transmitting
    assert not p.playing


def test_vox_ignores_loud_audio_while_a_clip_is_playing():
    """Courtesy/ID on simplex+VOX must not reopen COS from our own TX audio."""
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, vox_attack=0.02, vox_hold=0.1))
    p.play(np.full(BLOCK * 5, 0.5, dtype=np.float32))

    results, events = run(p, tone(1000, 0.2, amplitude=0.5))

    assert all(r.transmitting for r in results[:5])
    assert not any(isinstance(e, COSChanged) and e.active for e in events)
    assert not p.cos_open


def test_external_cos_source():
    p = AudioProcessor(ProcessorSettings(RATE, cos_source="external"))

    p.set_external_cos(True)
    assert p.process(silence(0.02)).events == [COSChanged(active=True)]


def magnitude_at(signal, freq):
    t = np.arange(len(signal)) / RATE
    return float(np.abs(np.dot(signal, np.exp(-2j * np.pi * freq * t))) * 2 / len(signal))


def test_ctcss_encode_is_added_while_transmitting_and_is_phase_continuous():
    p = AudioProcessor(ProcessorSettings(RATE, tx_ctcss_hz=100.0, tx_ctcss_level_db=-20))
    p.set_ptt(True)

    out = np.concatenate([r.out for r in run(p, silence(1.0))[0]])

    assert abs(magnitude_at(out, 100.0) - 0.1) < 0.005
    # No clicks: a clean sine never jumps more than one sample's worth.
    assert np.max(np.abs(np.diff(out))) < 0.1 * 2 * np.pi * 100 / RATE * 1.01


def test_no_ctcss_encode_when_not_transmitting():
    p = AudioProcessor(ProcessorSettings(RATE, tx_ctcss_hz=100.0))
    out = np.concatenate([r.out for r in run(p, silence(0.5))[0]])
    assert not out.any()


def test_ctcss_encode_strips_the_received_tone_from_repeated_audio():
    p = AudioProcessor(ProcessorSettings(RATE, vox_threshold_db=-40, tx_ctcss_hz=131.8))
    p.set_ptt(True)
    p.set_repeating(True)
    received = tone(1000, 1.0, 0.3) + ctcss_tone(88.5, RATE, RATE, amplitude=0.1).astype(np.float32)

    out = np.concatenate([r.out for r in run(p, received)[0]])[RATE // 4 :]

    assert magnitude_at(out, 88.5) < 0.005  # the user's tone is gone
    assert abs(magnitude_at(out, 1000) - 0.3) < 0.02  # voice passes
    assert abs(magnitude_at(out, 131.8) - 0.1) < 0.01  # the repeater's tone is there


def test_link_radio_processor_never_repeats_its_own_receiver():
    p = AudioProcessor(ProcessorSettings(RATE, cos_source="external", local_repeat=False))
    p.set_external_cos(True)
    p.set_repeating(True)
    p.set_ptt(True)

    result = p.process(tone(1000, 0.02))

    assert result.transmitting and not result.out.any()
    assert p.repeating_voice



def test_port_gets_only_repeated_voice_and_its_audio_is_transmitted():
    from audio_io.patch import LinkAudio

    p = AudioProcessor(ProcessorSettings(RATE, cos_source="external", dtmf_mute=False))
    port = LinkAudio(RATE)
    p.set_port(port)
    p.set_external_cos(True)
    p.process(tone(1000, 0.02))
    assert port.take_radio() is None  # carrier, but the controller isn't repeating it

    p.set_repeating(True)
    p.process(tone(1000, 0.02))
    assert port.take_radio().any()

    port.add_phone(np.full(BLOCK * 4, 0.1, dtype=np.float32))
    p.set_ptt(True)
    out = p.process(np.zeros(BLOCK, dtype=np.float32)).out
    np.testing.assert_allclose(out, 0.1, atol=1e-6)


def dtmf_energy(signal):
    return max(magnitude_at(signal, 770), magnitude_at(signal, 1336))


def repeating_processor(**settings):
    p = AudioProcessor(ProcessorSettings(RATE, cos_source="external", **settings))
    p.set_external_cos(True)
    p.set_repeating(True)
    p.set_ptt(True)
    return p


def transmitted(p, signal):
    return np.concatenate([p.process(b).out for b in blocks(signal)])


def test_dtmf_digits_are_not_retransmitted_but_the_voice_around_them_is():
    p = repeating_processor()
    voice = tone(400, 0.5)
    digit = dtmf_tone("5", RATE, int(0.2 * RATE)).astype(np.float32)

    results = [p.process(b) for b in blocks(np.concatenate([voice, digit, voice, silence(0.1)]))]
    out = np.concatenate([r.out for r in results])

    assert [e.digit for r in results for e in r.events if isinstance(e, DTMFDigit)] == ["5"]
    assert dtmf_energy(out) < 0.01
    assert magnitude_at(out[: int(0.4 * RATE)], 400) > 0.05
    assert magnitude_at(out[int(0.8 * RATE) :], 400) > 0.05


def test_a_digit_at_the_very_start_of_a_transmission_is_muted_from_its_first_block():
    p = repeating_processor()
    digit = dtmf_tone("#", RATE, int(0.2 * RATE)).astype(np.float32)

    out = transmitted(p, np.concatenate([digit, silence(0.2)]))

    assert not out.any()


def test_dtmf_passes_when_muting_is_off():
    p = repeating_processor(dtmf_mute=False)
    digit = dtmf_tone("5", RATE, int(0.2 * RATE)).astype(np.float32)

    out = transmitted(p, digit)

    assert dtmf_energy(out) > 0.05


def test_dtmf_is_muted_in_recordings_and_what_the_links_get():
    from audio_io.patch import LinkAudio

    p = repeating_processor()
    link = LinkAudio(RATE)
    p.set_link(link)
    p.start_capture(5.0)
    digit = dtmf_tone("7", RATE, int(0.2 * RATE)).astype(np.float32)

    transmitted(p, np.concatenate([tone(400, 0.2), digit, tone(400, 0.2)]))

    offered = []
    while (b := link.take_radio()) is not None:
        offered.append(b)
    assert dtmf_energy(p.stop_capture()) < 0.01
    assert offered and dtmf_energy(np.concatenate(offered)) < 0.01


def test_dmr_link_gets_repeated_voice_beside_allstar():
    from audio_io.patch import LinkAudio

    p = repeating_processor(dtmf_mute=False)
    link = LinkAudio(RATE)
    dmr = LinkAudio(RATE)
    p.set_link(link)
    p.set_dmr(dmr)

    transmitted(p, tone(400, 0.1))

    assert link.take_radio() is not None
    assert dmr.take_radio() is not None


def test_arc_link_gets_repeated_voice_beside_dmr():
    from audio_io.patch import LinkAudio

    p = repeating_processor(dtmf_mute=False)
    dmr = LinkAudio(RATE)
    arc = LinkAudio(RATE)
    p.set_dmr(dmr)
    p.set_arc(arc)

    transmitted(p, tone(400, 0.1))

    assert dmr.take_radio() is not None
    assert arc.take_radio() is not None


def test_arc_gateway_buses_beside_shared_arc_peer():
    from audio_io.patch import LinkAudio

    p = repeating_processor(dtmf_mute=False)
    arc = LinkAudio(RATE)
    allstar = LinkAudio(RATE)
    dmr_gw = LinkAudio(RATE)
    echolink = LinkAudio(RATE)
    p.set_arc(arc)
    p.set_arc_allstar(allstar)
    p.set_arc_dmr_gw(dmr_gw)
    p.set_arc_echolink(echolink)

    transmitted(p, tone(400, 0.1))

    assert arc.take_radio() is not None
    assert allstar.take_radio() is not None
    assert dmr_gw.take_radio() is not None
    assert echolink.take_radio() is not None


def test_repeat_audio_is_delayed_three_blocks_for_dtmf_muting():
    p = repeating_processor()

    outs = [p.process(b).out for b in blocks(tone(400, 0.1))]

    assert [bool(o.any()) for o in outs] == [False, False, False, True, True]


def test_squelch_tail_is_cut_when_the_carrier_drops():
    p = repeating_processor(dtmf_mute=False, squelch_tail_ms=100)
    signal = blocks(np.concatenate([tone(400, 0.4), (np.random.default_rng(2).standard_normal(int(0.1 * RATE)) * 0.3).astype(np.float32)]))
    outs = []
    for i, block in enumerate(signal):
        if i == len(signal) - 1:
            p.set_external_cos(False)  # squelch closes after the noise burst
        outs.append(p.process(block).out)
    outs += [p.process(np.zeros(BLOCK, dtype=np.float32)).out for _ in range(6)]
    out = np.concatenate(outs)

    noise_starts = int(0.4 * RATE) + 5 * BLOCK  # the 5-block (100 ms) delay
    assert np.abs(out[noise_starts:]).max() == 0
    assert magnitude_at(out[5 * BLOCK : noise_starts - BLOCK], 400) > 0.05


def test_transmit_delay_keys_up_first_and_clips_wait_for_it():
    p = AudioProcessor(ProcessorSettings(RATE, tx_delay_ms=50))
    p.play(np.full(BLOCK * 2, 0.5, dtype=np.float32))

    results = [p.process(np.zeros(BLOCK, dtype=np.float32)) for _ in range(6)]

    assert [r.transmitting for r in results] == [True] * 5 + [False]
    assert [bool(r.out.any()) for r in results] == [False, False, False, True, True, False]


def test_transmit_delay_only_at_key_up():
    p = repeating_processor(dtmf_mute=False, tx_delay_ms=40)

    outs = [p.process(b).out for b in blocks(tone(400, 0.2))]

    assert [bool(o.any()) for o in outs] == [False, False] + [True] * 8


def test_a_tone_burst_is_reported_and_not_repeated():
    p = repeating_processor(tone_burst_ms=300)
    results = [p.process(b) for b in blocks(np.concatenate([tone(1750, 0.5), silence(0.2), tone(400, 0.3)]))]
    out = np.concatenate([r.out for r in results])

    assert [e for r in results for e in r.events if isinstance(e, ToneBurst)] == [ToneBurst()]
    assert magnitude_at(out, 1750) < 0.01
    assert magnitude_at(out[-int(0.2 * RATE) :], 400) > 0.2  # the voice after it is


def test_tone_bursts_pass_through_when_not_used_for_access():
    p = repeating_processor()
    results = [p.process(b) for b in blocks(tone(1750, 0.5))]

    assert not [e for r in results for e in r.events if isinstance(e, ToneBurst)]
    assert magnitude_at(np.concatenate([r.out for r in results]), 1750) > 0.2


def test_receive_de_emphasis_and_transmit_pre_emphasis():
    def level(freq, **settings):
        out = transmitted(repeating_processor(**settings), tone(freq, 0.5, amplitude=0.1))
        return 20 * np.log10(magnitude_at(out[-int(0.2 * RATE) :], freq) / 0.1)

    assert level(3000) == pytest.approx(0, abs=0.5)
    assert level(1000, rx_deemphasis=True) == pytest.approx(0, abs=0.5)
    assert level(3000, rx_deemphasis=True) == pytest.approx(-6.7, abs=0.5)
    assert level(3000, tx_preemphasis=True) == pytest.approx(6.7, abs=0.5)
    assert level(3000, rx_deemphasis=True, tx_preemphasis=True) == pytest.approx(0, abs=0.5)
