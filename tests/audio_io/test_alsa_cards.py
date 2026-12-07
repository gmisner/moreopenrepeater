"""A sound card that has gone must be an error, not a PortAudio abort of the whole core."""
import pytest

from audio_io import alsa_cards, audio_stream
from audio_io.alsa_cards import card_and_device, ensure_cards_present


@pytest.fixture
def sysfs(tmp_path, monkeypatch):
    (tmp_path / "sys/class/sound").mkdir(parents=True)
    monkeypatch.setattr(alsa_cards, "SYS_ROOT", tmp_path)
    return tmp_path / "sys/class/sound"


def add_card(sound, card, device=0):
    (sound / f"card{card}").mkdir(exist_ok=True)
    (sound / f"pcmC{card}D{device}c").mkdir(exist_ok=True)
    (sound / f"pcmC{card}D{device}p").mkdir(exist_ok=True)


def no_sleep(_seconds):
    pass


def test_card_and_device_reads_the_alsa_address():
    assert card_and_device("All-In-One-Cable: USB Audio (hw:2,0)") == (2, 0)
    assert card_and_device("USB Audio Device: - (hw:3,1)") == (3, 1)
    assert card_and_device("default") is None
    assert card_and_device(None) is None
    assert card_and_device(4) is None


def test_a_present_card_passes(sysfs):
    add_card(sysfs, 2)
    ensure_cards_present("All-In-One-Cable: USB Audio (hw:2,0)", sleep=no_sleep)


def test_a_vanished_card_raises_instead_of_reaching_portaudio(sysfs):
    add_card(sysfs, 3)
    with pytest.raises(RuntimeError, match="sound card 2 is not there"):
        ensure_cards_present(("All-In-One-Cable: USB Audio (hw:2,0)", "All-In-One-Cable: USB Audio (hw:2,0)"), sleep=no_sleep)


def test_each_half_of_the_pair_is_checked(sysfs):
    add_card(sysfs, 3)
    add_card(sysfs, 2)
    (sysfs / "pcmC2D0p").rmdir()  # input there, output gone
    with pytest.raises(RuntimeError, match="sound card 2"):
        ensure_cards_present(("X (hw:3,0)", "Y (hw:2,0)"), sleep=no_sleep)
    ensure_cards_present(("X (hw:3,0)", "Y (hw:3,0)"), sleep=no_sleep)


def test_a_card_that_disappears_on_the_second_look_is_refused(sysfs):
    add_card(sysfs, 2)

    def drop_during_the_wait(_seconds):
        (sysfs / "pcmC2D0c").rmdir()

    with pytest.raises(RuntimeError, match="sound card 2"):
        ensure_cards_present("Z (hw:2,0)", sleep=drop_during_the_wait)


def test_names_without_an_alsa_address_are_not_checked(sysfs):
    ensure_cards_present(None, sleep=no_sleep)
    ensure_cards_present(("default", "default"), sleep=no_sleep)


def test_a_machine_without_sysfs_sound_is_not_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(alsa_cards, "SYS_ROOT", tmp_path)  # no sys/class/sound here
    ensure_cards_present("Z (hw:9,0)", sleep=no_sleep)


def test_the_stream_refuses_before_asking_portaudio_to_open_a_gone_card(sysfs, monkeypatch):
    class NeverTouched:
        def __getattr__(self, name):
            raise AssertionError(f"PortAudio was used ({name}) for a card that is gone")

    monkeypatch.setattr(audio_stream, "sd", NeverTouched())
    monkeypatch.setattr(alsa_cards, "SETTLE_SECONDS", 0)
    with pytest.raises(RuntimeError, match="sound card 2 is not there"):
        audio_stream.AudioStream(16000, 320, None, None, device=("A (hw:2,0)", "A (hw:2,0)"))
