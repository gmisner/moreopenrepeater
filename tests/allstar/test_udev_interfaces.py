"""Telling the repeater's interface from the link radio's (#221): the lister and the rule maker behind `setup.sh --link-radio`.

Two interfaces cannot both be /dev/moreopenrepeater-ptt, so the link radio's is named first by serial number (or USB
port) and the repeater's rule skips it. These run docker/udev/interfaces.sh against a made-up /sys."""
import subprocess
from pathlib import Path

DOCKER = Path(__file__).resolve().parents[2] / "docker"
SCRIPT = DOCKER / "udev" / "interfaces.sh"
PTT_RULE = DOCKER / "udev" / "61-moreopenrepeater-ptt.rules"


def add_hidraw(sys_root, name, vendor, product, serial, port):
    usb = sys_root / "devices" / "platform" / "usb1" / port
    usb.mkdir(parents=True, exist_ok=True)
    (usb / "idVendor").write_text(vendor + "\n")
    (usb / "idProduct").write_text(product + "\n")
    if serial is not None:
        (usb / "serial").write_text(serial + "\n")
    hid = usb / f"{port}:1.3" / f"0003:{vendor.upper()}:{product.upper()}.0001"
    hid.mkdir(parents=True)
    node = sys_root / "class" / "hidraw" / name
    node.mkdir(parents=True)
    (node / "device").symlink_to(hid)


def interfaces(*args, sys_root):
    return subprocess.run(["sh", str(SCRIPT), *args], env={"PATH": "/usr/bin:/bin", "MOR_SYS_ROOT": str(sys_root)}, capture_output=True, text=True, timeout=30)


def test_it_lists_both_interfaces_with_the_serial_number_each_answers_to(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "1209", "7388", "A1B2C3", "1-1.2")
    add_hidraw(tmp_path, "hidraw2", "0d8c", "0012", "D4E5F6", "1-1.4")
    out = interfaces("list", sys_root=tmp_path).stdout
    assert "/dev/hidraw0  AIOC  serial A1B2C3  on USB port 1-1.2  ->  --link-radio A1B2C3" in out
    assert "/dev/hidraw2  CM108/CM119 (0d8c:0012)  serial D4E5F6  on USB port 1-1.4  ->  --link-radio D4E5F6" in out


def test_it_says_when_nothing_is_plugged_in(tmp_path):
    assert "No CM108 or AIOC interface is plugged in." in interfaces("list", sys_root=tmp_path).stdout


def test_it_leaves_other_hid_devices_out(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "046d", "c31c", "KEYBOARD", "1-1.1")
    add_hidraw(tmp_path, "hidraw1", "1209", "7388", "A1B2C3", "1-1.2")
    out = interfaces("list", sys_root=tmp_path).stdout
    assert "KEYBOARD" not in out and "A1B2C3" in out


def test_an_interface_with_no_serial_number_is_offered_by_its_usb_port(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "0d8c", "0012", None, "1-1.4")
    out = interfaces("list", sys_root=tmp_path).stdout
    assert "no serial number" in out and "--link-radio port:1-1.4" in out


def test_two_interfaces_with_the_same_serial_number_are_offered_by_their_usb_ports(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "1209", "7388", "00000000", "1-1.2")
    add_hidraw(tmp_path, "hidraw1", "1209", "7388", "00000000", "1-1.4")
    out = interfaces("list", sys_root=tmp_path).stdout
    assert "another interface has the same one" in out
    assert "--link-radio port:1-1.2" in out and "--link-radio port:1-1.4" in out and "--link-radio 00000000" not in out


def test_the_rule_for_a_serial_number_names_that_interface_for_the_link_radio_and_marks_it(tmp_path):
    rule = interfaces("rule", "D4E5F6", sys_root=tmp_path).stdout
    lines = [line for line in rule.splitlines() if line.startswith("SUBSYSTEM")]
    assert len(lines) == 2  # the AIOC and the CM108
    for line in lines:
        assert 'ATTRS{serial}=="D4E5F6"' in line and 'SYMLINK+="moreopenrepeater-link"' in line
        assert 'ENV{MOREOPENREPEATER_LINK}="1"' in line and 'GROUP="audio"' in line and 'MODE="0660"' in line
        assert "moreopenrepeater-ptt" not in line
    assert 'ATTRS{idVendor}=="1209", ATTRS{idProduct}=="7388"' in lines[0] and 'ATTRS{idVendor}=="0d8c"' in lines[1]


def test_the_rule_for_a_usb_port_matches_the_socket_not_a_serial_number(tmp_path):
    rule = interfaces("rule", "port:1-1.4", sys_root=tmp_path).stdout
    assert rule.count('KERNELS=="1-1.4"') == 2 and "ATTRS{serial}" not in rule


def test_a_rule_is_not_made_for_text_that_could_break_out_of_the_rule(tmp_path):
    for bad in ('AB"CD', "a b", "x,SYMLINK+=evil", "port:1-1.4;", "port:", "port:abc"):
        result = interfaces("rule", bad, sys_root=tmp_path)
        assert result.returncode == 2 and result.stdout == "", bad
    empty = interfaces("rule", sys_root=tmp_path)
    assert empty.returncode == 2 and "rule needs the interface's serial number" in empty.stderr
    bad = interfaces("rule", 'AB"CD', sys_root=tmp_path)
    assert "does not look like a serial number" in bad.stderr
    assert "is not a USB port like 1-1.3" in interfaces("rule", "port:abc", sys_root=tmp_path).stderr
    assert interfaces("nonsense", sys_root=tmp_path).returncode == 2


def test_the_repeaters_rule_skips_an_interface_the_link_rule_marked():
    lines = PTT_RULE.read_text().splitlines()
    guard = lines.index('ENV{MOREOPENREPEATER_LINK}=="1", GOTO="moreopenrepeater_ptt_end"')
    label = lines.index('LABEL="moreopenrepeater_ptt_end"')
    names = [i for i, line in enumerate(lines) if 'SYMLINK+="moreopenrepeater-ptt"' in line]
    assert len(names) == 2 and all(guard < i < label for i in names)  # both name rules are inside what the guard skips


def test_the_repeaters_rule_still_names_both_kinds_of_interface():
    text = PTT_RULE.read_text()
    assert 'ATTRS{idVendor}=="1209", ATTRS{idProduct}=="7388"' in text and 'ATTRS{idVendor}=="0d8c"' in text
    assert "moreopenrepeater-link" not in text.replace("60-moreopenrepeater-link.rules", "").replace("/dev/moreopenrepeater-link", "")


# -- the Winlink packet radio's interface (docs/winlink.md) ----------------------------------------------------------------


def test_the_listing_offers_each_interface_for_the_packet_radio_too(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "1209", "7388", "A1B2C3", "1-1.2")
    add_hidraw(tmp_path, "hidraw2", "0d8c", "0012", None, "1-1.4")
    out = interfaces("list", sys_root=tmp_path).stdout
    assert "--link-radio A1B2C3  (or --packet-radio A1B2C3)" in out
    assert "--link-radio port:1-1.4  (or --packet-radio port:1-1.4)" in out


def test_the_packet_rule_names_that_interface_for_the_packet_radio_and_marks_it_for_the_repeaters_rule(tmp_path):
    rule = interfaces("rule", "D4E5F6", "packet", sys_root=tmp_path).stdout
    lines = [line for line in rule.splitlines() if line.startswith("SUBSYSTEM")]
    assert len(lines) == 2
    for line in lines:
        assert 'ATTRS{serial}=="D4E5F6"' in line and 'SYMLINK+="moreopenrepeater-packet"' in line
        assert 'ENV{MOREOPENREPEATER_PACKET}="1"' in line and 'GROUP="audio"' in line and 'MODE="0660"' in line
        assert "moreopenrepeater-ptt" not in line and "moreopenrepeater-link" not in line and "MOREOPENREPEATER_LINK" not in line
    assert interfaces("rule", "port:1-1.4", "packet", sys_root=tmp_path).stdout.count('KERNELS=="1-1.4"') == 2


def test_the_link_rule_is_what_it_was_when_no_kind_is_given(tmp_path):
    assert interfaces("rule", "D4E5F6", sys_root=tmp_path).stdout == interfaces("rule", "D4E5F6", "link", sys_root=tmp_path).stdout
    assert "moreopenrepeater-packet" not in interfaces("rule", "D4E5F6", sys_root=tmp_path).stdout


def test_an_unknown_kind_and_text_that_could_break_out_of_the_packet_rule_make_no_rule(tmp_path):
    bad = interfaces("rule", "D4E5F6", "ptt", sys_root=tmp_path)
    assert bad.returncode == 2 and bad.stdout == "" and "unsupported rule kind" in bad.stderr
    for text in ('AB"CD', "a b", "x,SYMLINK+=evil", "port:1-1.4;", "port:abc"):
        result = interfaces("rule", text, "packet", sys_root=tmp_path)
        assert result.returncode == 2 and result.stdout == "", text


def test_the_repeaters_rule_skips_the_packet_radios_interface_too_and_names_the_repeaters_exactly_as_before():
    lines = PTT_RULE.read_text().splitlines()
    label = lines.index('LABEL="moreopenrepeater_ptt_end"')
    guards = [lines.index(f'ENV{{{mark}}}=="1", GOTO="moreopenrepeater_ptt_end"') for mark in ("MOREOPENREPEATER_LINK", "MOREOPENREPEATER_PACKET")]
    names = [i for i, line in enumerate(lines) if 'SYMLINK+="moreopenrepeater-ptt"' in line]
    assert len(names) == 2 and all(max(guards) < i < label for i in names)
    # the repeater's own interface: the same two lines it always had
    assert 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="7388", GROUP="audio", MODE="0660", SYMLINK+="moreopenrepeater-ptt"' in lines
    assert 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0d8c", GROUP="audio", MODE="0660", SYMLINK+="moreopenrepeater-ptt"' in lines


# -- the primary repeater's separate receive and transmit interfaces (#613) ------------------------------------------------


def rule_lines(text):
    return [line for line in text.splitlines() if line and not line.startswith("#")]


def test_the_split_rules_name_each_interface_for_its_role_and_mark_it_for_the_repeaters_rule_to_skip(tmp_path):
    for kind, serial, name, mark in (
        ("rx", "A1B2C3", "mor-repeater-rx", "MOREOPENREPEATER_RX"),
        ("tx", "D4E5F6", "mor-repeater-tx", "MOREOPENREPEATER_TX"),
    ):
        result = interfaces("rule", serial, kind, sys_root=tmp_path)
        assert result.returncode == 0, result.stderr
        lines = rule_lines(result.stdout)
        assert len(lines) == 2  # one for an AIOC, one for a CM108
        for line in lines:
            assert f'ATTRS{{serial}}=="{serial}"' in line and f'SYMLINK+="{name}"' in line
            assert f'ENV{{{mark}}}="1"' in line and 'GROUP="audio"' in line and 'MODE="0660"' in line
            assert "moreopenrepeater-ptt" not in line and "moreopenrepeater-link" not in line


def test_two_identical_interfaces_are_told_apart_by_usb_port_for_the_two_roles(tmp_path):
    rx = interfaces("rule", "port:1-1.2", "rx", sys_root=tmp_path).stdout
    tx = interfaces("rule", "port:1-1.4", "tx", sys_root=tmp_path).stdout
    assert all('KERNELS=="1-1.2"' in line and "mor-repeater-rx" in line for line in rule_lines(rx))
    assert all('KERNELS=="1-1.4"' in line and "mor-repeater-tx" in line for line in rule_lines(tx))
    assert "ATTRS{serial}" not in rx + tx


def test_the_split_rules_refuse_text_that_could_break_out_of_the_rule(tmp_path):
    for kind in ("rx", "tx"):
        for text in ('AB"CD', "a b", "x,SYMLINK+=evil", "port:1-1.4;", "port:abc", ""):
            result = interfaces("rule", text, kind, sys_root=tmp_path)
            assert result.returncode == 2 and result.stdout == "", (kind, text)


def test_the_repeaters_rule_skips_the_split_receive_and_transmit_interfaces_too():
    lines = PTT_RULE.read_text().splitlines()
    label = lines.index('LABEL="moreopenrepeater_ptt_end"')
    guards = [
        lines.index(f'ENV{{{mark}}}=="1", GOTO="moreopenrepeater_ptt_end"')
        for mark in ("MOREOPENREPEATER_LINK", "MOREOPENREPEATER_PACKET", "MOREOPENREPEATER_RX", "MOREOPENREPEATER_TX")
    ]
    names = [i for i, line in enumerate(lines) if 'SYMLINK+="moreopenrepeater-ptt"' in line]
    assert len(names) == 2 and all(max(guards) < i < label for i in names)


def test_the_listing_points_at_the_split_repeater_flag_only_when_there_are_two_interfaces(tmp_path):
    add_hidraw(tmp_path, "hidraw0", "1209", "7388", "A1B2C3", "1-1.2")
    assert "--split-repeater" not in interfaces("list", sys_root=tmp_path).stdout
    add_hidraw(tmp_path, "hidraw1", "1209", "7388", "D4E5F6", "1-1.4")
    assert "--split-repeater RX_ID TX_ID" in interfaces("list", sys_root=tmp_path).stdout
