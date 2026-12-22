"""A primary repeater with a separate receive and a separate transmit interface (#613).

The rule these keep: each role is one physical USB interface, found by its USB identity and never by a hidraw number, and
anything that cannot be told for sure is refused rather than guessed at, so the wrong radio is never keyed. These run the
real identity checks against a made-up /sys/class/hidraw and real character devices (/dev/null and friends stand in for the
hidraw nodes; only their device numbers matter), with the hid device itself faked."""
import errno
import logging
import os
import shutil
import types

import pytest

import api.live_audio as module
from api.live_audio import RX_COS_RETRY_SECONDS, primary_cm108_from_env
from controller.state_machine import RepeaterConfig

from test_live_audio import FakeCM108, make_live

# Three different character devices: the receive and transmit interfaces, and where the receiver turns up after a replug.
TX_NODE, RX_NODE, REPLUGGED_RX_NODE = "/dev/null", "/dev/zero", "/dev/urandom"


def number(path):
    status = os.stat(path)
    return f"{os.major(status.st_rdev)}:{os.minor(status.st_rdev)}"


class Bus:
    """A made-up /sys/class/hidraw. Each hidraw node says which character device it is and which USB interface it belongs to."""

    def __init__(self, sysfs):
        self.sysfs = sysfs
        self.nodes = {}

    def plug(self, name, char_device, identity):
        (self.sysfs / name).mkdir(exist_ok=True)
        (self.sysfs / name / "dev").write_text(number(char_device) + "\n")
        self.nodes[name] = identity

    def unplug(self, name):
        shutil.rmtree(self.sysfs / name)
        del self.nodes[name]

    def find(self):
        return [{"path": f"/dev/{name}", "name": "AIOC", "stable_id": identity} for name, identity in sorted(self.nodes.items())]


@pytest.fixture
def bus(tmp_path, monkeypatch):
    sysfs = tmp_path / "sys-hidraw"
    sysfs.mkdir()
    monkeypatch.setattr(module, "_HIDRAW_SYSFS", sysfs)
    return Bus(sysfs)


class FakeHid:
    """Stands in for LinuxHidrawDevice. `broken` makes every read and write fail as an unplugged interface does."""

    opened = []

    def __init__(self, path):
        self.path = path
        self.reports = []
        self.closed = False
        self.broken = False
        self.buttons = 0
        FakeHid.opened.append(self)

    def write_report(self, report):
        if self.broken:
            raise OSError(errno.ENODEV, "gone")
        self.reports.append(report)

    def get_input_report(self, length):
        if self.broken:
            raise OSError(errno.ENODEV, "gone")
        return bytes([self.buttons, 0, 0, 0, 0])

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_hid(monkeypatch):
    FakeHid.opened = []
    monkeypatch.setattr(module, "LinuxHidrawDevice", FakeHid)
    return FakeHid


@pytest.fixture
def split(bus, tmp_path):
    """The usual install: two interfaces with two stable names, and the environment that points the core at them."""
    tx_alias, rx_alias = tmp_path / "mor-repeater-tx", tmp_path / "mor-repeater-rx"
    tx_alias.symlink_to(TX_NODE)
    rx_alias.symlink_to(RX_NODE)
    bus.plug("hidraw0", TX_NODE, "tx-usb")
    bus.plug("hidraw1", RX_NODE, "rx-usb")
    env = {"MOREOPENREPEATER_CM108_HIDRAW": str(tx_alias), "MOREOPENREPEATER_RX_CM108_HIDRAW": str(rx_alias)}
    return types.SimpleNamespace(bus=bus, tx_alias=tx_alias, rx_alias=rx_alias, env=env)


def repoint(alias, char_device):
    alias.unlink()
    alias.symlink_to(char_device)


# -- finding out which interface a name is ---------------------------------------------------------------------------------


def test_a_name_is_the_one_usb_interface_whose_node_has_the_same_device_number(split):
    assert module._explicit_cm108_identity(str(split.tx_alias), split.bus.find) == "tx-usb"
    assert module._explicit_cm108_identity(str(split.rx_alias), split.bus.find) == "rx-usb"


def test_a_name_that_is_not_a_character_device_or_not_there_is_refused(split, tmp_path):
    plain = tmp_path / "plain-file"
    plain.write_text("")
    with pytest.raises(ValueError, match="not a character device"):
        module._explicit_cm108_identity(str(plain), split.bus.find)
    with pytest.raises(OSError):
        module._explicit_cm108_identity(str(tmp_path / "nothing-here"), split.bus.find)


def test_a_name_that_matches_no_interface_is_refused(split):
    split.bus.unplug("hidraw1")  # the node behind the receive name is gone
    with pytest.raises(ValueError, match="cannot uniquely identify"):
        module._explicit_cm108_identity(str(split.rx_alias), split.bus.find)


def test_two_interfaces_that_cannot_be_told_apart_are_refused(split):
    split.bus.plug("hidraw2", REPLUGGED_RX_NODE, "rx-usb")  # a second node claiming the receiver's USB identity
    with pytest.raises(ValueError, match="ambiguous"):
        module._explicit_cm108_identity(str(split.rx_alias), split.bus.find)


def test_an_interface_with_no_usb_identity_is_refused(split):
    split.bus.plug("hidraw1", RX_NODE, None)
    with pytest.raises(ValueError, match="cannot uniquely identify"):
        module._explicit_cm108_identity(str(split.rx_alias), split.bus.find)


# -- starting -------------------------------------------------------------------------------------------------------------


def test_both_interfaces_are_opened_by_their_own_names_and_released_unkeyed(split):
    tx, rx = primary_cm108_from_env(split.env, split.bus.find)
    assert tx.path == str(split.tx_alias) and rx.path == str(split.rx_alias)
    assert tx._preferred_id == "tx-usb" and rx._preferred_id == "rx-usb"
    keyed = bytes([0x00, 0x00, 1 << 2, 1 << 2, 0x00])  # PTT is GPIO3: bit 2 of the level and of the output mask
    for interface in (tx, rx):
        assert interface.device.reports and keyed not in interface.device.reports  # written once, with PTT off


def test_the_same_interface_under_both_names_is_refused_and_nothing_is_opened(split, fake_hid):
    repoint(split.rx_alias, TX_NODE)  # both names now lead to the transmit interface
    with pytest.raises(ValueError, match="different"):
        primary_cm108_from_env(split.env, split.bus.find)
    assert fake_hid.opened == []


def test_a_missing_interface_stops_the_start_and_closes_what_was_opened(split, fake_hid):
    split.bus.unplug("hidraw1")
    with pytest.raises(ValueError, match="cannot uniquely identify"):
        primary_cm108_from_env(split.env, split.bus.find)
    assert all(device.closed for device in fake_hid.opened)  # nothing is left holding the transmitter's interface


def test_only_one_of_the_two_names_set_is_refused_rather_than_guessed(split):
    with pytest.raises(ValueError, match="explicit"):
        primary_cm108_from_env({"MOREOPENREPEATER_RX_CM108_HIDRAW": str(split.rx_alias)}, split.bus.find)
    with pytest.raises(ValueError, match="explicit"):
        primary_cm108_from_env({**split.env, "MOREOPENREPEATER_CM108_HIDRAW": "auto"}, split.bus.find)


def test_a_link_radio_on_one_of_the_primary_interfaces_is_refused_and_the_link_is_off_unless_named(split, tmp_path):
    link_alias = tmp_path / "moreopenrepeater-link"
    link_alias.symlink_to(REPLUGGED_RX_NODE)
    split.bus.plug("hidraw2", REPLUGGED_RX_NODE, "link-usb")
    tx, _rx = primary_cm108_from_env(split.env, split.bus.find)
    assert module.link_cm108_from_env(split.env, tx, split.bus.find) is None  # not "auto": it would take a primary interface
    on_the_receiver = {**split.env, "MOREOPENREPEATER_LINK_CM108_HIDRAW": str(split.rx_alias)}
    with pytest.raises(ValueError, match="cannot share"):
        primary_cm108_from_env(on_the_receiver, split.bus.find)
    with pytest.raises(ValueError, match="cannot share"):
        module.link_cm108_from_env(on_the_receiver, tx, split.bus.find)
    on_its_own = {**split.env, "MOREOPENREPEATER_LINK_CM108_HIDRAW": str(link_alias)}
    primary_cm108_from_env(on_its_own, split.bus.find)
    link = module.link_cm108_from_env(on_its_own, tx, split.bus.find)
    assert link is not None and link.path == str(link_alias)


def test_without_the_receive_setting_nothing_changes(split):
    shared_only = {"MOREOPENREPEATER_CM108_HIDRAW": str(split.tx_alias)}
    tx, rx = primary_cm108_from_env(shared_only, split.bus.find)
    assert rx is None and tx is not None


# -- USB re-enumeration and unplugging while running ------------------------------------------------------------------------


def test_the_receiver_comes_back_by_its_usb_identity_after_it_is_replugged_under_a_new_node(split):
    _tx, rx = primary_cm108_from_env(split.env, split.bus.find)
    old = rx.device
    old.broken = True  # unplugged
    split.bus.unplug("hidraw1")
    repoint(split.rx_alias, REPLUGGED_RX_NODE)
    split.bus.plug("hidraw5", REPLUGGED_RX_NODE, "rx-usb")  # back, as a different node (and so a different number)
    assert rx.read_inputs() == (0, 0)
    assert rx.device is not old and rx.device.path == str(split.rx_alias) and old.closed
    assert rx._preferred_id == "rx-usb"


def test_an_unplugged_receiver_stays_unreadable_until_it_is_back(split):
    _tx, rx = primary_cm108_from_env(split.env, split.bus.find)
    rx.device.broken = True
    split.bus.unplug("hidraw1")
    split.rx_alias.unlink()  # udev removes the name with the node
    with pytest.raises(OSError):
        rx.read_inputs()
    split.rx_alias.symlink_to(RX_NODE)
    split.bus.plug("hidraw1", RX_NODE, "rx-usb")
    assert rx.read_inputs() == (0, 0)  # and it is found again by itself


def test_a_name_that_now_leads_to_a_different_interface_is_never_opened_or_written_to(split):
    """The transmitter is unplugged and its name comes to lead to the receiver's interface (or any other)."""
    tx, _rx = primary_cm108_from_env(split.env, split.bus.find)
    tx.device.broken = True
    repoint(split.tx_alias, RX_NODE)  # the transmit name now leads to the receiver's interface
    split.bus.unplug("hidraw0")
    opened_before = len(FakeHid.opened)
    with pytest.raises(OSError):
        tx.set_ptt(True)
    assert len(FakeHid.opened) == opened_before  # the wrong interface was never opened, so it was never keyed


def test_a_name_that_changes_between_looking_it_up_and_opening_it_is_still_refused(split, fake_hid):
    """The reopen looks the name up, then opens it: the open checks the identity again, so a replug in between cannot slip by."""
    interface = module._open_explicit_cm108(str(split.rx_alias), "rx-usb", split.bus.find)
    opened_before = len(fake_hid.opened)
    repoint(split.rx_alias, TX_NODE)
    with pytest.raises(OSError, match="identity"):
        interface._open_device(str(split.rx_alias))
    assert len(fake_hid.opened) == opened_before
    repoint(split.rx_alias, RX_NODE)
    assert interface._open_device(str(split.rx_alias)).path == str(split.rx_alias)


def test_the_receiver_never_reopens_as_the_transmitter(split):
    _tx, rx = primary_cm108_from_env(split.env, split.bus.find)
    rx.device.broken = True
    repoint(split.rx_alias, TX_NODE)  # the receive name now leads to the transmit interface
    opened_before = len(FakeHid.opened)
    with pytest.raises(OSError):
        rx.read_inputs()
    assert len(FakeHid.opened) == opened_before


# -- the repeater with two interfaces ---------------------------------------------------------------------------------------


class LostRx(FakeCM108):
    """A receive interface whose reads can be made to fail the way an unplugged one does."""

    def __init__(self):
        super().__init__()
        self.lost = False

    def read_cos(self):
        if self.lost:
            raise OSError(errno.ENODEV, "CM108 is unavailable")
        return super().read_cos()


def cm108_config(**changes):
    return RepeaterConfig(callsign="W1AW", audio_enabled=True, cos_source="cm108", ptt_output="cm108", **changes)


def test_the_status_says_so_while_the_receive_interface_cannot_be_read_and_stops_saying_so_when_it_can():
    rx, tx = LostRx(), FakeCM108()
    live, _service, clock, _engines = make_live(cm108_config(), cm108=tx, rx_cm108=rx)
    try:
        cos = live.engine._cos_input
        assert live.status()["rx_cm108_error"] is None
        rx.lost = True
        cos()
        assert live.status()["rx_cm108_error"] == module.RX_LOST_MESSAGE and "restart the core" in module.RX_LOST_MESSAGE
        rx.lost = False
        clock["mono"] += RX_COS_RETRY_SECONDS
        cos()
        assert live.status()["rx_cm108_error"] is None
    finally:
        live.shutdown()
    shared, *_ = make_live(cm108_config(), cm108=FakeCM108())
    try:
        assert shared.status()["rx_cm108_error"] is None
    finally:
        shared.shutdown()


def test_a_lost_receiver_is_not_probed_at_the_poll_rate():
    rx, tx = LostRx(), FakeCM108()
    reads = []
    rx.read_cos = lambda: reads.append(1) or (_ for _ in ()).throw(OSError(errno.ENODEV, "gone"))
    live, _service, clock, _engines = make_live(cm108_config(), cm108=tx, rx_cm108=rx)
    try:
        cos = live.engine._cos_input
        for _ in range(200):  # four seconds of polling at 50 Hz, with the clock held still
            cos()
        assert len(reads) == 1
        clock["mono"] += RX_COS_RETRY_SECONDS
        cos()
        assert len(reads) == 2
    finally:
        live.shutdown()


def test_a_receiver_that_is_lost_while_the_carrier_is_open_reads_as_no_carrier_and_is_logged_once(caplog):
    """The transmitter is keyed by the other interface, so a stuck-open carrier would hold it up until the timeout."""
    rx, tx = LostRx(), FakeCM108()
    live, _service, clock, _engines = make_live(cm108_config(), cm108=tx, rx_cm108=rx)
    try:
        cos = live.engine._cos_input
        rx.cos_active_low = False
        rx.cos = True
        assert cos() is True
        rx.lost = True
        with caplog.at_level(logging.INFO, logger="moreopenrepeater.audio"):
            assert [cos(), cos(), cos()] == [False, False, False]
            lost = [r for r in caplog.records if "can't be read" in r.getMessage()]
            assert len(lost) == 1 and lost[0].levelno == logging.ERROR
            rx.lost = False
            assert cos() is False  # not asked again yet: a lost interface is tried once a second, not at the 50 Hz poll
            clock["mono"] += RX_COS_RETRY_SECONDS
            assert cos() is True  # and read again as soon as the interface answers
            assert [r for r in caplog.records if "being read again" in r.getMessage()]
    finally:
        live.shutdown()


def test_a_shared_interface_still_reports_its_own_read_failure_to_the_engine():
    """Without a separate receiver nothing about the COS path changes: the engine sees the error as it always has."""
    shared = LostRx()
    live, _service, _clock, _engines = make_live(cm108_config(), cm108=shared)
    try:
        assert live.engine._cos_input == shared.read_cos
        shared.lost = True
        with pytest.raises(OSError):
            live.engine._cos_input()
    finally:
        live.shutdown()


def test_the_status_says_which_interface_is_which():
    rx, tx = FakeCM108(), FakeCM108()
    rx.device, tx.device = types.SimpleNamespace(path="/dev/mor-repeater-rx"), types.SimpleNamespace(path="/dev/mor-repeater-tx")
    live, _service, _clock, _engines = make_live(cm108_config(), cm108=tx, rx_cm108=rx)
    try:
        status = live.status()
        assert (status["split_cm108"], status["rx_cm108_path"], status["tx_cm108_path"]) == (True, "/dev/mor-repeater-rx", "/dev/mor-repeater-tx")
        assert live.rx_cm108 is rx and live.cm108 is tx
    finally:
        live.shutdown()
    shared_live, *_ = make_live(cm108_config(), cm108=tx)
    try:
        assert shared_live.status()["split_cm108"] is False and shared_live.rx_cm108 is None
    finally:
        shared_live.shutdown()


def test_the_sound_cards_follow_each_interfaces_usb_identity_and_not_the_saved_names(monkeypatch):
    rx, tx = FakeCM108(), FakeCM108()
    rx._preferred_id, tx._preferred_id = "rx-usb", "tx-usb"
    monkeypatch.setattr(module, "list_audio_devices", lambda: [
        {"name": "hw:1,0", "stable_id": "tx-usb", "inputs": 1, "outputs": 2},
        {"name": "hw:2,0", "stable_id": "rx-usb", "inputs": 1, "outputs": 2},
        {"name": "hw:3,0", "stable_id": "other", "inputs": 1, "outputs": 2},
    ])
    config = cm108_config(audio_input_device="hw:3,0", audio_output_device="hw:3,0")  # saved names that are not either one
    live, _service, _clock, _engines = make_live(config, cm108=tx, rx_cm108=rx)
    try:
        assert live.engine._stream.device == ("hw:2,0", "hw:1,0")  # capture on the receiver, playback on the transmitter
        status = live.status()
        assert (status["input_device"], status["output_device"]) == ("hw:2,0", "hw:1,0")
    finally:
        live.shutdown()


def test_a_sound_card_that_cannot_be_matched_to_its_interface_fails_the_start_instead_of_guessing(monkeypatch):
    rx, tx = FakeCM108(), FakeCM108()
    rx._preferred_id, tx._preferred_id = "rx-usb", "tx-usb"
    monkeypatch.setattr(module, "list_audio_devices", lambda: [
        {"name": "hw:1,0", "stable_id": "tx-usb", "inputs": 1, "outputs": 2},
        {"name": "hw:2,0", "stable_id": "rx-usb", "inputs": 0, "outputs": 2},  # the receiver has no capture side here
    ])
    live, _service, _clock, engines = make_live(cm108_config(), cm108=tx, rx_cm108=rx)
    try:
        assert live.engine is None and not engines  # nothing opened on a default card, nothing keyed
        assert tx.ptt == [] and rx.ptt == []
    finally:
        live.shutdown()


def test_a_split_repeater_without_its_transmit_interface_does_not_start():
    live, _service, _clock, engines = make_live(cm108_config(), cm108=None, rx_cm108=FakeCM108())
    try:
        assert live.engine is None and not engines
        assert live.error and "TX" in live.error
    finally:
        live.shutdown()


def test_the_save_audio_names_still_choose_the_cards_when_there_is_one_shared_interface():
    config = cm108_config(audio_input_device="BlackHole 2ch", audio_output_device="Speakers")
    live, _service, _clock, _engines = make_live(config, cm108=FakeCM108())
    try:
        assert live.engine._stream.device == ("BlackHole 2ch", "Speakers")
        assert (live.status()["input_device"], live.status()["output_device"]) == ("BlackHole 2ch", "Speakers")
    finally:
        live.shutdown()
