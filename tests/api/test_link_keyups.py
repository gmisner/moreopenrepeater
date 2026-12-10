from api.link_keyups import KEYUPS_KEPT, LEAD_SECONDS, VOICE_MIN_MS, LinkKeyupLog

STEP = 0.02


def key_up(log, *, start, blocks, peak=0.5, tail=3):
    """Offer `blocks` of voice while keyed, then unkey. Returns the time after the key-up."""
    t = start
    log.tick(True, t, 1000.0 + t)
    for _ in range(blocks):
        log.voice(peak, t)
        t += STEP
        log.tick(True, t, 1000.0 + t)
    for _ in range(tail):
        t += STEP
        log.tick(True, t, 1000.0 + t)
    log.tick(False, t, 1000.0 + t)
    return t


def test_a_key_up_counts_its_voice_peak_and_time():
    log = LinkKeyupLog()
    key_up(log, start=10.0, blocks=50, peak=0.5)

    [keyup] = log.snapshot()
    assert keyup["id"] == 1 and keyup["in_progress"] is False
    assert keyup["voice_ms"] == 1000 and keyup["result"] == "voice"
    assert -6.1 < keyup["peak_db"] < -5.9
    assert keyup["started_at"] == 1010.0
    assert 1000 <= keyup["keyed_ms"] <= 1200


def test_a_key_up_with_no_voice_says_so():
    log = LinkKeyupLog()
    key_up(log, start=0.0, blocks=0, tail=70)  # keyed about 1.4 s, nothing offered (the tone alone)

    [keyup] = log.snapshot()
    assert keyup["voice_ms"] == 0 and keyup["result"] == "no_voice"
    assert keyup["peak_db"] == -120.0 and keyup["keyed_ms"] > 1000


def test_voice_below_the_minimum_is_not_voice_sent():
    log = LinkKeyupLog()
    key_up(log, start=0.0, blocks=(VOICE_MIN_MS // 20) - 1)
    assert log.snapshot()[0]["result"] == "no_voice"


def test_silence_blocks_do_not_count():
    log = LinkKeyupLog()
    log.tick(True, 0.0, 1.0)
    for i in range(20):
        log.voice(0.001, i * STEP)
    assert log.snapshot()[0]["voice_ms"] == 0


def test_a_key_up_in_progress_is_marked_and_grows():
    log = LinkKeyupLog()
    log.tick(True, 0.0, 1.0)
    log.voice(0.3, 0.0)
    log.tick(True, 0.5, 1.5)
    assert log.snapshot()[0]["in_progress"] is True and log.snapshot()[0]["keyed_ms"] == 500
    log.tick(False, 0.6, 1.6)
    assert log.snapshot()[0]["in_progress"] is False


def test_voice_offered_just_before_the_transmitter_keyed_belongs_to_the_key_up():
    log = LinkKeyupLog()
    for i in range(5):
        log.voice(0.4, i * STEP)  # offered before the controller keyed the PTT
    log.tick(True, 5 * STEP, 100.0)
    log.tick(False, 1.0, 101.0)
    assert log.snapshot()[0]["voice_ms"] == 100


def test_stale_voice_from_long_before_is_not_carried_into_the_next_key_up():
    log = LinkKeyupLog()
    for i in range(5):
        log.voice(0.4, i * STEP)  # the link was timed out: this was never sent
    log.tick(True, LEAD_SECONDS + 5.0, 100.0)
    log.tick(False, LEAD_SECONDS + 6.0, 101.0)
    assert log.snapshot()[0]["voice_ms"] == 0


def test_keeps_the_newest_first_and_only_so_many():
    log = LinkKeyupLog()
    t = 0.0
    for _ in range(KEYUPS_KEPT + 5):
        t = key_up(log, start=t + 1.0, blocks=20)

    ids = [keyup["id"] for keyup in log.snapshot()]
    assert len(ids) == KEYUPS_KEPT
    assert ids[0] == KEYUPS_KEPT + 5 and ids == sorted(ids, reverse=True)


def test_the_count_and_last_start_cover_every_key_up_not_only_the_kept_ones():
    log = LinkKeyupLog()
    assert log.count == 0 and log.last_started() is None
    t = 0.0
    for _ in range(KEYUPS_KEPT + 5):
        t = key_up(log, start=t + 1.0, blocks=20)

    assert log.count == KEYUPS_KEPT + 5 and len(log.snapshot()) == KEYUPS_KEPT
    assert log.last_started() is not None and log.last_started() < t
