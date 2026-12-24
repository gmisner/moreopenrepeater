# Raspberry Pi deployment

Runs as a single systemd service (`api.app:main`, which is the FastAPI
backend + dashboard + background tick/APRS/link loops, all in-process --
see the README's architecture section). Assumes Raspberry Pi OS Bookworm
(64-bit, Debian 12-based), which ships Python 3.11.2, satisfying this
project's `>=3.11` requirement.

## Supported platforms and hardware verification

Release and performance work treat the **Raspberry Pi 3 Model B+** (64-bit OS,
**arm64**) as the smallest supported Pi ([#233](https://github.com/gmisner/moreopenrepeater/issues/233)).
Container images and CI build **linux/amd64** and **linux/arm64** only; **32-bit
armhf / armv7** is not published or tested.

| Model | OS / CPU | Native install | Containers (`docker/`) | Project verification |
| --- | --- | --- | --- | --- |
| **Pi 3 Model B+** | Pi OS 64-bit, arm64 | Primary target | Measured ([docker.md](docker.md#measured-on-a-pi)) | Maintainer bench: synthetic audio timing, AIOC, Docker soak, USB `dwc_otg.speed=1` notes |
| **Pi 4 Model B** | Pi OS 64-bit, arm64 | Supported | arm64 image expected to run | Maintainer field: Digirig Lite + CM108 on air ([troubleshooting Digirig + HT](troubleshooting-digirig-ht.md)); not the audio CPU benchmark rig |
| **Pi 400** | Same SoC as Pi 4 | Same as Pi 4 | Same as Pi 4 | Not tested separately |
| **Pi 5** | Pi OS 64-bit, arm64 | Untested by project | Untested | GPIO code handles the RP1 `gpiochip` ([`pi_gpio.py`](../src/audio_io/pi_gpio.py)); no soak or bench numbers |
| **Pi 2, Zero, Zero 2 W** | — | Not supported | Not supported | Too little RAM/CPU; no project testing |

**How to read verification elsewhere**

| Label | Meaning |
| --- | --- |
| **Simulation / CI** | pytest, fake clocks, synthetic audio, Mac loopback, VMs. Safe for logic; **not** physical radio or PTT verification. |
| **Maintainer bench** | Scripts and measurements on the maintainer's Pi 3B+ (or rig named in the doc). |
| **Maintainer field** | On-air bring-up written up by maintainers (for example Digirig on a Pi 4). |
| **Community recipe** | Entries in [known-working-configs.md](known-working-configs.md) from operators; the project does not re-test every listed rig. |

Before trusting a CM108-family interface on air, run [`scripts/cm108_check.py`](../scripts/cm108_check.py) on the host with the repeater stopped. Simulation and dashboard tests do not prove RF or PTT behavior.

## Quick install

```
curl -fsSL https://raw.githubusercontent.com/gmisner/moreopenrepeater/main/scripts/install-pi.sh | sudo bash
```

`scripts/install-pi.sh` does sections 1-5 below (and generates an admin
password), and running it again updates an existing install. Options go
after `-s --`, following `bash`:

- `--channel stable|beta|dev` picks which releases to follow (default
  **stable** — use that for any repeater on the air; `beta` is for a test
  repeater trying the next release; `dev` follows every push to `main`).
  See [Updates](#6-updates).
- `--localhost` listens on `127.0.0.1` only (dashboard from the Pi itself, or
  via SSH tunnel / Tailscale). `--lan` listens on every interface
  (`0.0.0.0`), the default for a fresh install, so other devices on the LAN
  can open `http://<pi-ip>:8000`. Updates keep the existing bind address
  unless you pass one of these flags. See [Security](#security-sign-in-users-and-https).
- `--allstar` also installs AllStarLink (ASL3) from its apt repository, for
  linking and autopatch. It gives the controller an AMI login of its own
  (usable only from the Pi) and lets it edit the node's settings; see
  [allstar.md](allstar.md). On a new ASL3 it also turns off ASL3's USB radio
  drivers (`chan_simpleusb`, `chan_usbradio`), which would otherwise open the
  controller's sound card, and it keeps `manager.conf` and `pjsip.conf`
  (AMI logins, the phone line's SIP password) from other users. Then set the
  portal node number on the dashboard's **AllStarLink** page (or with
  `sudo asl-menu`). EchoLink is turned on from the same page.
- `--protect-sd` keeps the logs in memory to spare the SD card, and
  `--no-protect-sd` stops doing so; see [SD card](#sd-card).

```
curl -fsSL https://raw.githubusercontent.com/gmisner/moreopenrepeater/main/scripts/install-pi.sh | sudo bash -s -- --allstar
```

The rest of this page is the same procedure by hand.

This page describes the native install. To move an installed native repeater to the container install
(`docker/`), do not install fresh: use `docker/migrate-from-native.sh`, which begins with a dry run and
leaves this install's data as it is, so you can go back. See
[Moving from the native install](docker.md#moving-from-the-native-install).

## 1. System packages

```
sudo apt update
sudo apt install -y python3-venv python3-dev libportaudio2 espeak-ng alsa-utils
```

`libportaudio2` is PortAudio's runtime library, needed by `sounddevice`
(`audio_io`'s stream layer) even before any real audio hardware is
attached. The installer puts **Piper** (`piper-tts[http]`) in the venv and
downloads the `en_US-amy-low` voice under `data/piper/` on first
install — that is the default neural voice for IDs and announcements on a
Pi (American female, low quality so speaks stay fast; `medium`/`high`
voices are selectable but often take many seconds per phrase on a Pi). The
API keeps a localhost
`piper.http_server` running so the ONNX model stays loaded; one-shot
`piper` CLI invokes reload the model every time and often time out on a
Pi. Later updates reuse those files and a pip wheel cache under
`/var/cache/moreopenrepeater/pip`. If Piper is missing, `espeak-ng` (from
apt) is the fallback; without either, IDs fall back to CW. Sites that
already had **Kokoro** keep it installed on update, but Piper is preferred
when both are present so the controller is not pegged by Kokoro loads.
`alsa-utils` provides `amixer`, which interface board presets use to set
the sound card's levels.

## 2. Dedicated user + install location

Runs as its own unprivileged system user rather than `pi`/root -- the
`audio_io.cm108` GPIO driver and `sounddevice` need real device access
(handled by the udev rule + group membership below), but nothing here
needs to run as root. The code itself belongs to root and only `data/` to
the service, so a compromised dashboard can't change the code (which the
updater runs as root).

```
sudo useradd --system --no-create-home --home-dir /opt/moreopenrepeater --shell /usr/sbin/nologin moreopenrepeater
sudo usermod -aG audio,dialout,gpio,systemd-journal moreopenrepeater   # hidraw, USB-serial, GPIO, journalctl

sudo git clone --branch stable https://github.com/gmisner/moreopenrepeater.git /opt/moreopenrepeater
cd /opt/moreopenrepeater
sudo python3 -m venv .venv
sudo .venv/bin/pip install -e .
sudo install -d -o moreopenrepeater -g moreopenrepeater data
```

An editable install (`-e .`) is deliberate, not just a dev convenience:
`api.app`'s default data/log paths resolve relative to the installed
package's location on disk (`DEFAULT_DATA_DIR`/`DEFAULT_LOG_PATH` in
`src/api/app.py`), which only lands somewhere sensible -- next to the repo
checkout, at `/opt/moreopenrepeater/data` -- when installed this way. Set
`MOREOPENREPEATER_DATA_DIR`/`MOREOPENREPEATER_LOG_PATH` (see the env file
below) if you'd rather use e.g. `/var/lib/moreopenrepeater`.

## 3. CM108 USB sound-card interface permissions

`/dev/hidrawN` device nodes are root-only by default, and the process runs
as `moreopenrepeater`, not root:

```
sudo cp packaging/99-cm108.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

(Membership in the `audio` group, done above, is what the rule grants
access to.) Plug in the interface and confirm with
`ls -l /dev/hidraw*` -- it should show `root audio` ownership, mode
`crw-rw----`.

The service finds the interface itself when it starts, so after plugging
one in for the first time, restart it (`sudo systemctl restart moreopenrepeater`).
If the interface drops later (USB glitch, reseat), health checks reopen
CM108 hidraw by USB identity without a service restart (PTT/COS I/O still
reopens it too), and both the repeater and linked-radio live audio engines
restart themselves if an ALSA stream died. Saved PortAudio names are matched
back to the same USB card when `hw:N` moves. The N in `/dev/hidrawN` depends
on what else is plugged in, so it's looked up by USB identity rather than
configured.
With more than one CM108, pick one with
`MOREOPENREPEATER_CM108_HIDRAW=/dev/hidrawN` in the env file (next
section), or set it to `off` to ignore the interface.

With an interface found, the live audio engine keys the radio through the CM108's
GPIO3 (PTT) whenever it transmits, and "CM108 COS input" becomes available
as the carrier-detect source. That's the chip's volume-down input, which is
where URI/RIM/DMK-style interfaces wire the receiver's COS (the same as
AllStarLink's SimpleUSB driver). **COS polarity** on the Radio interface
card says which level means carrier: "Active low" (the default, the pin
pulled to ground) matches SimpleUSB's `carrierfrom=usbinvert`, and "Active
high" matches `carrierfrom=usb`. Reading it needs Linux 5.11 or later,
which every current Raspberry Pi OS has.

A plain USB sound dongle can be turned into an interface with a transistor
and a little soldering: see [cm108-wiring.md](cm108-wiring.md).

Before going on the air, check the interface with the repeater stopped and
a dummy load on the transmitter. Use `.venv` for a manual or older installation.

```
sudo systemctl stop moreopenrepeater
sudo -u moreopenrepeater /opt/moreopenrepeater/.venv-current/bin/python /opt/moreopenrepeater/scripts/cm108_check.py
```

It names the chip, keys PTT for a second, then shows COS and the GPIO
inputs live for 15 seconds while you key a radio on the receive frequency.
Add `--outputs 1,4` to switch spare pins on and off too. PTT is left off
when it exits, even on Ctrl-C.

### GPIO pins

The interface's spare pins are set up under **Audio & tones → CM108 GPIO
pins**: GPIO1, GPIO2 and GPIO4, and GPIO5-8 on CM119-family chips (GPIO3 is
PTT, and on a CM108AH GPIO2 isn't a real pin). Check which ones your
interface brings out to its connector.

- An **output** drives the pin high when on, for a relay driver, a fan or a
  remote reset. Outputs are switched on the Audio page or the dashboard, and
  by a DTMF macro with the "Switch a GPIO output" action (on, off, toggle,
  or on for up to 60 seconds). The macro says what it did on the air. Outputs
  start off whenever the repeater starts.
  **Output schedules**, below the pins, switch an output on at a set time on
  chosen weekdays and off after a number of minutes (0 leaves it on): a
  light from 18:00 for 300 minutes, say. Times are the station's clock.
  Switching a scheduled output off by hand keeps it off until the next
  start, and after a restart an output that should be on comes back on. The
  dashboard shows when a scheduled output goes off.
- An **input** shows on or off on the dashboard, for a door switch or a
  power-fail alarm. Changes are written to the log. Tick **On when the pin
  reads low** for a switch or relay contact that pulls the pin to ground.
  An input can say something on the air when it turns on and when it turns
  off ("Commercial power has failed."), and run a saved DTMF macro, for
  example one that switches an output or plays an announcement. It waits
  for a clear channel like any announcement. A change only counts once it
  has held for a second, so a bouncing contact acts once. The state at
  startup isn't treated as a change.

The pins come straight from the chip and can't power a relay coil: drive
one through a transistor.

### Site sensors

**Features → Site sensors** reads analog values the digital GPIO pins can't:
cabinet temperature, battery voltage, generator fuel, supply voltage.

- A **DS18B20** on the Pi's 1-wire bus (`dtoverlay=w1-gpio` in
  `/boot/firmware/config.txt`, then reboot). Leave the device id blank to
  use the first `28-*` sensor that shows up under `/sys/bus/w1/devices`.
- An **ADS1115** on I2C (`dtparam=i2c_arm=on`). Each channel (0–3) is a
  sensor; set **scale** and **offset** so a voltage divider reads in real
  units (for example scale 11 for a 10:1 divider into the ±4.096 V range).
  The Pi installer adds the `moreopenrepeater` user to the `i2c` group so
  the service can open `/dev/i2c-*`; on Docker or other hosts grant the same
  access to your I2C device nodes.

Each sensor has a name, units, optional high and low thresholds, and
**hysteresis** so a reading near the limit doesn't alert repeatedly. Crossed
thresholds go out through the same **Alerts & health** phone channels; tick
**Speak on air** to also announce the crossing. Turn on **Poll sensors in
the background** so readings update on the dashboard and history accumulates
in `data/sensors.db`. A DTMF macro with the **Site sensor reading** action
speaks one sensor (by id) or every configured sensor when the argument is
blank ("Battery thirteen point two volts"). Missing hardware is skipped —
the service keeps running without the chip attached.

### Transmitter fan

**Audio & tones → Transmitter fan** runs a cooling fan while the repeater
transmits, and keeps it running for a while after the transmitter unkeys
(**Run on**, 3 minutes to start with). The fan goes on a spare CM108 pin or
a Raspberry Pi header pin (BCM number; GPIO26 is header pin 37). A CM108
pin used for the fan can't also be set up in the CM108 GPIO pins card, and
a Pi pin can't be one the repeater, monitor receiver or link radio already
uses.

Fill in **Also run above** to also run the fan while the Pi's CPU is at
least that hot (read every 10 seconds); it stops once the CPU has cooled
5 °C. The dashboard's GPIO card shows the fan, and how much run-on time is
left.

A pin can't power a fan: switch it with a relay, or a logic-level MOSFET
with a diode across the fan. Pick **Active low** for a relay board that
switches on when its input is pulled low. The fan starts off when the
repeater starts, and goes off when the service stops.

### PTT and COS on the Pi's own pins

Without a CM108 (a sound card with no GPIO, or a HAT), PTT and COS can use
the Pi's 40-pin header instead. On the Radio interface card, set **PTT**
and/or **Carrier detect** to "Raspberry Pi GPIO pin". Pins are BCM GPIO
numbers; the defaults are GPIO17 (header pin 11) for PTT and GPIO27 (header
pin 13) for COS, with ground on header pin 9 or 14. The pins are held only
while live audio runs. The service user needs the `gpio` group, which the
installer adds.

The Pi's pins are 3.3 V only and can't drive a radio's PTT line directly:

```
GPIO17 (pin 11) ──[ 2.2k-4.7k ]── base
                                    2N3904   collector ── radio PTT
                                             emitter ──── ground (pin 9)
```

With this circuit, set **PTT polarity** to "Active high". Prefer it to
"Active low" wiring: at power-up, and whenever the repeater isn't running,
the pin is low, so an active-low PTT would key the radio while the Pi
boots.

For COS, a receiver output that pulls to ground on carrier (open collector)
goes straight to GPIO27, with **COS polarity** "Active low"; the repeater
turns on the Pi's internal pull-up. A COS output that goes to 5 V or more on
carrier must go through a transistor, as in
[cm108-wiring.md](cm108-wiring.md#cos) (collector to GPIO27, still "Active
low"). "Active high" turns on the pull-down instead, for a 3.3 V signal that
goes high on carrier.

### PTT and COS on a serial port

Interfaces that key with a serial port's RTS or DTR line (USB-serial
adapters, RigBlaster-style boxes, an AIOC's COM port) and report carrier on
CTS, DSR or DCD work too, on the repeater and the link radio. Set **PTT**
and/or **Carrier detect** to "Serial port" and pick the port. The list shows
`/dev/serial/by-id/...` names first: unlike `/dev/ttyUSB0`, they don't change
when adapters are plugged in a different order. PTT and COS can share one
port (say RTS and DCD), and the link radio can use other lines of the same
port. The service user needs the `dialout` group, which the installer adds.

"Active high" means the line is on (asserted): positive voltage on a real
RS-232 port, but usually *low* on a 3.3 V or 5 V TTL adapter, which inverts.
If the radio keys when it should be idle, or the repeater sees a carrier
that isn't there, switch the polarity.

Use active-high PTT where you can. Opening a serial port turns RTS and DTR
on, so the repeater turns the PTT line off straight away; with active-high
PTT the kernel also turns it off if the service stops or crashes. With
active-low PTT the line is left on when the service stops, which keeps the
radio unkeyed, but there's nothing holding it while the Pi boots.

An RS-232 RTS/DTR line swings to about -6 V when off, so key the radio
through a transistor or an opto-isolator, not straight into the PTT input:

```
RTS ──[ 4.7k ]──┬── base
                │     2N3904   collector ── radio PTT
     1N4148 ────┘     emitter ──── ground (DB9 pin 5)
     (anode to ground, so -V doesn't reach the base)
```

### Setup wizard and interface boards

The first time an admin opens the dashboard, a setup wizard asks for the
callsign and station ID, the interface board, and the sound devices. It then
sends a test ID and offers to create an admin account. It can be skipped, and
run again from **Audio & tones → Radio interface → Run setup wizard**.

Community-tested host / radio / interface recipes (exact PTT, COS, and level
starting points) live in [known-working-configs.md](known-working-configs.md).
Prefer those when your hardware is listed; open a PR there if you bring up
something new.

Picking a board sets its PTT and carrier-detect wiring and, if asked, its
mixer levels (with `amixer`, on the ALSA card of the chosen output device;
the service user's `audio` group membership gives it access):

| Board | PTT | Carrier detect | Levels |
|---|---|---|---|
| Generic CM108/CM119 USB interface | CM108 GPIO3 | CM108 VOL_DN, active low | (left alone) |
| DMK URI | CM108 GPIO3 | CM108 VOL_DN, active low | Speaker 75%, Mic 18 dB |
| Digirig Lite | CM108 GPIO3 | Audio level (VOX); wire the COS pad for CM108 COS | Speaker 75%, Mic 18 dB, Auto Gain off |
| USB-RIM Lite | CM108 GPIO3 | CM108 VOL_DN, active low | Speaker 75%, Mic 18 dB |
| AIOC | CM108 GPIO3 | virtual COS on VOL_DN | (left alone) |
| SVXLink Card (F5UII/F8ASB) | GPIO16; port 2: GPIO17 | GPIO19, active low; port 2: GPIO18 | Speaker 75%, Mic 69% |
| SVXLink Basic Board | GPIO24; port 2: GPIO18 | GPIO23, active high; port 2: GPIO25 | Speaker 75%, Mic 69% |

On the two-port boards, port 2 becomes the [link radio](#link-radio) when
its sound devices are chosen. Digirig Lite has no USB-serial port (CM108
audio + GPIO3 PTT only). Digirig confirms Pi USB detection can be flaky
(including after reboot); if the Lite vanishes on boot or when an HT
transmits near the Pi, see
[Digirig Lite + HT: USB drops on TX](#digirig-lite--ht-usb-drops-on-tx) —
that is usually RFI, not a missing RTS/DTR line. The ICS Pi Repeater boards
are listed but can't be selected yet: their PTT is on an I/O expander rather
than a header pin, and each port is one channel of a stereo codec. The
presets are in `src/api/boards.json`. Changing the wiring by hand afterwards
marks the station as set up by hand.

### Sound card levels

**Audio & tones → Sound card levels** has a slider for each of the
interface's own volume controls: the capture levels on the input device's
card (Receive) and the playback levels on the output device's card
(Transmit). When the [link radio](#link-radio) has its own sound devices
chosen, **Link receive** and **Link transmit** sliders appear for that
dongle (a second Digirig / CM108) the same way. A CM108's Mic playback
control only loops receive audio back out to the radio, so it isn't listed.

A USB interface forgets its levels when it's unplugged, and the service user
can't run `sudo alsactl store`, so the controller keeps them in its own
config and sets them with `amixer` every time that radio's audio starts: at
boot, after a restart, and when the sound devices change. They're saved by
control name, so they follow the interface if its ALSA card number changes.
A board preset's levels are saved the same way (including the link card on
two-port boards). A level set from a terminal with `amixer` or `alsamixer`
shows as **not saved** until you move its slider or press **Save current
levels**.

### Audio devices

In the dashboard, open **Audio & tones → Radio interface**: pick the CM108
as both input and output (it shows up as something like `USB Audio Device`),
choose the carrier-detect source, and enable live audio. Without a COS wire,
"Audio level (VOX)" works with a receiver whose squelch mutes its audio
output; set the VOX threshold a few dB above the idle level shown on the
meter. VOX closes after **VOX hold** of quiet, except when the quiet comes
right after a DTMF digit: then it waits **VOX hold after a DTMF digit**
(3 seconds by default), so someone dialing slowly isn't cut off between keys.

**First key-up.** With a dummy load or low power, key a radio into the
repeater and check:

1. The dashboard's RX and PTT indicators follow the radio (COS/VOX and PTT).
2. VOX threshold sits a few dB above the idle receive level, so quiet
   receiver hiss doesn't hold the repeater open. Use **Audio & tones →
   Record & score** (5 s capture or upload a WAV) to A/B Mic gain with
   peak/RMS/CTCSS stats, **Receiver openings** for what actually opened
   COS, and **Test ID** on the Radio interface card to verify the TX path.
3. TX gain is loud enough on the air without clipping; use a second radio
   or the monitor if you have one.
4. **Audio glitches** on the Radio interface card stays near zero while
   someone talks (dropped or late audio blocks). A desktop Chromium session
   on the Pi itself still competes for CPU — close DevTools if you use the
   local browser, or prefer the dashboard from another computer / phone.
   Live GPIO and linked-radio status are pushed over `/ws/status` (not
   polled every second), and the service runs at a higher nice so the
   radio path keeps priority under load. Raspberry Pi OS Lite remains the
   quietest setup.

### On-Pi Chromium: stuck nav, high load, audio glitches

Managing the dashboard **from Chromium on the same Pi** that runs the
controller is supported, but it shares CPU with PortAudio. Operators hit
this in the field as:

- load average climbing (Chromium often ~100–160% CPU) while
  `moreopenrepeater` fights for the rest;
- `journalctl -u moreopenrepeater` showing `audio glitch` /
  overrun / underrun lines while a heavy page is open;
- sidebar clicks feeling dead **only after opening Dashboard** (Activity
  and other pages still navigated fine).

What we changed (stable from v2026.11.12.2 onward; thrash fix in
v2026.11.12.4; more poll cuts in later stables):

| Symptom | Fix |
| --- | --- |
| 1 Hz `GET /api/gpio` + `/api/link-radio` while Dashboard open | Push those snapshots on `/ws/status` (#205 / #206) |
| Audio & tones polling three endpoints every 250 ms | Default live poll ~1 s; operator can pick Smooth / Balanced / Light under the display menu (#207 / #208) |
| Dashboard re-rendering on every 50 ms controller tick | Status WebSocket only notifies when a display fingerprint changes; Dashboard uses narrow status contexts so the shell/nav do not re-render on every TX/RX frame (#209 / #210) |
| Desktop starving audio under equal nice | `Nice=-10` / `CPUWeight=200` on `moreopenrepeater.service` |
| Background tab still applying every status frame | Skip React updates from `/ws/status` while the tab is hidden; apply the latest frame when it becomes visible again |
| Map / AllStar hot polls while those pages are open | APRS stations ~15 s; AllStar status/links ~10 s; Dashboard link polls skip when the tab is hidden |

After an update you may see **“moreopenrepeater was updated on the server.
Reload to get the latest dashboard.”** — that is expected; click Reload (or
hard-refresh) so the tab drops the old JS.

If glitches remain with local Chromium open, use **Light** live meters, close
DevTools, or open the dashboard from another machine. Occasional idle
overrun/underrun lines can still appear under contention; they are logged
and counted on **Audio & tones → Radio interface**.
A command's reply comes that much later after the last key.
"CTCSS tone present" opens only when a sub-audible tone is decoded,
which requires the receiver's audio to be unfiltered (discriminator or
flat audio) so the tone reaches the sound card.

**Receiver openings** (on the same page) lists every time the receiver
opened since the service started: its length, the gap since the one before,
the level when it opened and at its peak, the strongest frequency and how
much of the audio was at it, any CTCSS tone or DTMF digits, and how long
after the repeater unkeyed it came. Each one is also logged
(`moreopenrepeater.receiver`). Use it to find what keys the repeater by
itself:
- a steady tone shows as nearly 100% at one frequency;
- openings a fixed time apart point at another transmitter on a schedule;
- openings a fixed time after the repeater unkeys point at it hearing itself
  or another radio answering it.

**Audio glitches** lists each 20 ms block of audio lost since live audio
started, with the controller's state and whether it was transmitting. Each
one is also logged. The status line under the level meter counts them by
kind:
- **transmit gaps:** no audio was ready when the sound card needed it. While
  transmitting, that's a short dropout on the air.
- **receive drops:** processing fell behind and a received block was thrown
  away.
- **overruns and underruns:** reported by the sound card driver itself.

With a linked radio, **Audio → Diagnostics** puts the same counters for both
radios side by side (see
[Digirig Lite + HT: USB drops on TX](#digirig-lite--ht-usb-drops-on-tx)).

Three settings shape the audio around each transmission:

- **Mute DTMF tones** (Transmit audio, on by default): commands are still
  decoded, but the tones are never transmitted, sent to AllStar or the link
  radio, recorded, or put on the public listening page or Broadcastify. That
  way nobody can copy a control code off the air. Repeated audio runs 60 ms
  behind the receiver, so a digit is silenced from its first moment. The
  dashboard's "Receiver" listen source still carries the raw receiver audio,
  for checking levels.
- **Squelch-tail removal** (Carrier detect): cut this many milliseconds from
  the end of each transmission, so the burst of noise before the receiver's
  squelch closes isn't repeated. 100-200 ms suits most receivers. Repeated
  audio is delayed by the same amount (or by 60 ms, if that's longer).
- **Transmit delay** (PTT): key up, then wait before any audio, for a
  transmitter, a power amplifier, or listeners' squelch that's slow to open.
  Clips such as the ID wait out the delay instead of losing their start.
  50-100 ms suits most radios.

The link radio has its own transmit delay and squelch-tail removal, and
follows the DTMF muting setting.

Audio taken from a radio's discriminator, or fed to a flat (unemphasized)
transmitter input, skips the radio's own FM emphasis. The two switches under
**Sound devices** put it back: 6 dB per octave between 300 and 3000 Hz, with
1 kHz left at 0 dB.

- **De-emphasize receive audio** for discriminator audio, which otherwise
  sounds thin and hissy when repeated. CTCSS decoding works either way.
- **Pre-emphasize transmit audio** for a flat transmitter input. The highs
  come out about 7 dB louder, so turn the transmit gain down if voice peaks
  clip.

### Access

The **Timing** page sets how a local user brings the repeater up.

- **Carrier**: any carrier, or with a required CTCSS tone, carrier plus the
  tone on every transmission.
- **CTCSS tone opens it, then carrier**: the first transmission needs the
  required tone. After that, a user without it gets through until the hang
  time runs out and the transmitter unkeys. This suits a repeater that wants
  a tone to keep interference out but has visitors whose radios can't send one.
- **1750 Hz tone burst**: the European way to open a repeater. The burst has
  to last at least the set length (300 ms by default) and can come just before
  keying up or at the start of the transmission. Carrier alone then works
  until the repeater drops. The burst is muted, like DTMF, so it isn't
  repeated.

A CTCSS tone that's decoded after the squelch has already opened, since
decoding takes about a second, now brings the repeater up during that same
transmission. Before, the user was ignored until they keyed up again.

### Monitor receiver

A second receiver can be plugged into a second USB sound card and set up under
**Audio & tones → Monitor receiver**: an aviation or weather frequency, or a
radio listening to the repeater from across town. Pick its sound card as the
input. It has to be a different device from the repeater's receiver. Then
choose a squelch:

- **Audio level**: for a radio whose squelch mutes its audio output. Set the
  threshold a few dB above the idle level on the meter.
- **Raspberry Pi GPIO pin**: the radio's COS or busy line on a header pin
  (GPIO22, header pin 15, by default; 3.3 V only). It can't share a pin with the
  repeater's PTT or COS.
- **Always open**: everything the radio puts out.

Listen to it with the **Monitor** button (it shows the name you give it) on
the dashboard's Listen live card. With recording on, each transmission it hears
is saved under **Recordings → Monitor receiver**, kept as long as
the repeater's recordings, and transcribed if transcripts are on.

The monitor is receive-only by construction. It opens an input-only audio
stream, and nothing connects it to the transmitter, the controller, the public
listening page or Broadcastify. Retransmitting other services isn't allowed
(47 CFR 97.113).

### Link radio

A second transceiver on its own USB sound card can link the repeater to a
far station over RF, such as another repeater's input or a simplex link
frequency. Set it up under **Audio & tones → Link radio**. Live audio has to
be on, and the link radio needs its own input and output devices, not the
repeater's (or the monitor receiver's).

```
local user ──> repeater RX ──┬──> repeater TX
                             └──> link radio TX ──> far station
far station ──> link radio RX ──> repeater TX (link courtesy tone)
```

- **Local users go out the link radio.** Its transmitter keys while the
  repeater repeats a local user, then unkeys half a second after they do
  (with a courtesy tone on the link if that's ticked). Kerchunks and signals
  without the access tone aren't sent. The repeater's own IDs stay off the
  link unless you tick **Also on linked radio** under Identification (then
  the same short or long ID plays on the link TX when the far end isn't
  keyed). Announcements stay off the link unless you tick **Also on Linked
  Radio** for that announcement.
- **The far end keys the repeater** like a linked node: shared timeout,
  and the link courtesy tone when it unkeys. What the far end says is never sent
  back out the link radio.
- **It never transmits over the far end.** While the link radio hears a
  signal, its transmitter stays off.
- **Its own timeout** (**Link timeout**, 3 minutes by default) ends one long
  transmission out the link radio with the timeout tone. The link stays off until
  that user unkeys.
- **It identifies** with the station ID (the same CW or voice ID as the
  repeater, never the long ID) within the repeater's ID interval of its first transmission, and
  every interval while it keeps transmitting, keying up by itself if needed,
  but never over the far end (47 CFR 97.119). If the link frequency is in a
  band or service with different rules, check them, and set the ID interval
  to suit.

Detect the far end with **Audio level (VOX)** (for a radio whose squelch
mutes its audio), **CTCSS tone present**, a **Raspberry Pi GPIO pin** (GPIO23,
header pin 16, by default), **this link radio's CM108 COS** (on its Digirig /
URI — not the repeater's) or a **serial port** line. Key it with a
**Raspberry Pi GPIO pin** (GPIO24, header pin 18, by default; through a
transistor as above), **this link radio's CM108 PTT** (GPIO3 on that same
dongle), a **serial port** line, or **nothing** for a radio that keys itself
on audio with its own VOX. Pins and serial lines can't be shared with the
repeater's PTT and COS or the monitor's squelch. The link CM108 is found by
itself at startup (the first one the repeater isn't using). Pick one with
`MOREOPENREPEATER_LINK_CM108_HIDRAW=/dev/hidrawN` in the env file, or set
it to `off`. Digirig Lite has no USB-serial port: use CM108 PTT and VOX COS
unless you wired the COS pad. **Transmit CTCSS tone** adds a tone under the
link transmitter for a far repeater that needs one to open.

To connect and disconnect the link over the air, add DTMF macros with the
"Link radio on" and "Link radio off" actions (put a secret code in the
pattern). They save the setting and say what they did.

#### Digirig Lite + HT: USB drops on TX

Two different USB problems show up with Digirig Lite on a Raspberry Pi.
Digirig (K0TX / contact@digirig.net, Nov 2026) confirms **unreliable USB
detection** on Pi (and some Android hosts) is a known Lite issue — devices
may not come back cleanly after a reboot even with no RF. Separately, a
Lite feeding a Baofeng-class HT (BF-F8HP Pro / similar) as the link radio
may disconnect or reset **around transmit**: `dmesg` shows a USB drop,
CM108/hidraw writes fail with `ENODEV`, and PTT or audio looks dead until
unplug/replug or a service restart. That mid-key failure is usually **RFI /
layout**, not a missing RTS/DTR serial PTT. Digirig Lite has **no** USB-serial
device (CM108 audio + GPIO3 PTT only); serial RTS/DTR is Digirig **Mobile**
(CP2102), not Lite. Controller board preset: Digirig Lite → PTT **CM108**,
COS **VOX** (unless the COS pad is wired).

**Hardware options Digirig recommends** (for detection and bus integrity):

| Option | Notes |
|--------|--------|
| **Powered USB hub** | Conditions the USB path; often the first thing to try with two Lites on a Pi |
| **Digirig Mobile** | Internal hub that conditions USB for the Pi; also has CP2102 serial if you need RTS/DTR |
| **Next-revision Digirig Lite** | Digirig has offered limited early-access units with improved USB detection — ask them |
| **Digirig HAT** (upcoming) | Dual-radio Raspberry Pi board aimed for end of year; [preview PDF](https://drive.google.com/file/d/1ROQxQ85Eejh7VIE4hI8sKK8NkWSvJ2Up/view?usp=sharing) — follow Digirig’s email list / Instagram |

The RFI case often shows up as **choppy audio** before a hard disconnect:
`rx_db` swings from hot (e.g. −5) to near silence (−60…−80) every half-second
while the link HT is keyed, and `dmesg` logs `error -32` / `error -71` on the
C-Media device. One Digirig + one HT is also **half-duplex**: in repeater
mode the controller keys that HT on COS, so receive audio dies as soon as
PTT asserts — use **Timing → Simplex node** for a single-HT local radio, or
separate RX and TX radios for a live local repeater. Longer bring-up notes
(Mic levels, simplex poll commands, RFI checklist, Digirig guidance):
[troubleshooting Digirig + HT](troubleshooting-digirig-ht.md).

**Clear the repeater first with Audio → Diagnostics.** The tab (or
`GET /api/audio/diagnostics`, also saved as `audio-diagnostics.json` in the
support bundle) shows the repeater and the linked radio side by side about
once a second: receive level, receiving/transmitting, sample rate, and the
four glitch counters for each, plus how full the audio crossing between them
is. Key a local user so the link radio transmits and watch both columns.
"Late blocks" and "Dropped" at zero only mean something if audio crossed, so
check **Crossed** (blocks carried across, and how long ago the last one went)
and **Played out** (audio the receiving side actually played) went up while
someone was talking, and that the linked radio's **Times keyed** went up too.
**Audio restarts** counts each time a side's sound card dropped and was
reopened since the core started. If
the **repeater's** counters stay flat while the **linked radio's** receive
level swings from hot to near silence (or its overrun/underrun counters
climb, or it reports a stream restart), the repeater's software audio path is
fine: the problem is RF getting into the link side's USB interface or the
USB bus itself, so work the hardware list above. Counters that climb on
**both** sides together point at the Pi itself (CPU load, a shared hub). Use
**Copy JSON** to paste a snapshot into an issue, and **Troubleshoot link /
Digirig** on the same page to walk the wiring.

**Voice keys the link but the far end hears nothing or static: Audio → Link
check.** The software can only measure up to the linked radio's sound card, so
this tab draws the path (repeater receive, bridge, link sound card) in solid
boxes and everything past it (Digirig and cable, radio mic and RF, the far
repeater) dashed, as "needs a listener". Its key-up table lists the last 50
times the link keyed, with the seconds of **voice** each carried. Voice counts
only speech the repeater sent to the link, not the link's own CTCSS tone, so a
key-up with only tone shows no voice. Short taps on the mic do that: the
carrier stays open about a second after speech, so the link keys with no voice
in it. Talk for a few seconds, and if a key-up shows several seconds of voice
but the far side still hears static or nothing, the trouble is after the sound
card. Work the checklist on the tab (a second radio beside the linked radio,
a hand-key test, power setting, cable and plug) and use **Copy report** to
paste the result into an issue. The history is in memory, so a core restart
clears it. Times show your browser's clock, with the radio's own clock beside
them when it is in another zone.

When the bus still dies mid-key, software can soften the failure:
[#96](https://github.com/gmisner/moreopenrepeater/issues/96) recovers
CM108/AIOC hidraw after a USB drop without a full service restart;
[#111](https://github.com/gmisner/moreopenrepeater/issues/111) ignores a
vanished CM108 during watchdog unkey (`ENODEV`). Soft recovery also covers
the linked radio's audio stream and CM108, and rematches sound cards when
`hw:N` renumbers. Field notes for this layout:
[#119](https://github.com/gmisner/moreopenrepeater/issues/119).
Lasting recovery still needs the interface to stay attached — powered hub
or Mobile, ferrites on the Digirig USB cable, HT antenna away from the
Pi/USB run, and low HT power for bring-up.

Operator checklist (Linked Radio + Digirig Lite):

- [ ] Live audio on; Linked Radio enabled as **link** (fixed frequency), not
  remote base (unless CAT + Mobile/other radio).
- [ ] Digirig chosen as **linked** input/output only.
- [ ] PTT = CM108; COS = VOX (or wired CM108 COS).
- [ ] Digirigs on a **powered USB hub** (or Digirig Mobile) if they vanish
  after reboot or under TX.
- [ ] HT on the **other band** from the repeater; low power; antenna clear
  of the Pi/USB.
- [ ] Ferrites on USB (and cable dress) if TX correlates with USB
  disconnects.
- [ ] Optional: note model / frequency / notes on the Linked Radio page for
  the next operator.
- [ ] If the *local* radio is also a single Digirig + HT, use **simplex node**
  (or separate RX/TX HTs) — see
  [troubleshooting Digirig + HT](troubleshooting-digirig-ht.md).

### Remote base

Set **Use it as** to **A remote base** to put the link radio on another band
for users to tune by DTMF. It works like the link above (its own timeout,
courtesy tone and ID, and it never transmits over the far end), with these
differences:

- **It's off until someone turns it on** with a "Link radio on" macro, which
  answers "Remote base on, 146.52, simplex, no tone." "Link radio off" turns
  it off.
- **It turns itself off** after **Turn off after** minutes (10 by default)
  with nobody using it, saying "Remote base off". If it still owes an ID, it
  sends that first.
- **It's tuned over a CAT cable** through Hamlib's `rigctld`, which supports
  most transceivers. Install it and start it for the radio, for example:

  ```
  sudo apt install libhamlib-utils
  rigctl -l | less                      # find the radio's model number
  rigctld -m <model> -r /dev/ttyUSB1 -s 9600
  ```

  Leave **Radio control** at `localhost:4532` (rigctld's default) or point it
  at another host. Run rigctld as a systemd service so it starts at boot. Use
  a different serial port from the PTT and COS lines.

DTMF macros tune it. Each one answers with the new frequency, or says the
radio didn't respond:

| Action | Keyed | Does |
| --- | --- | --- |
| Remote base frequency | the pattern, the frequency, `#` | MHz with `*` as the decimal point (`146*94#`), or digits with the first three as MHz (`146940#`). Tunes simplex. |
| Remote base shift | the pattern | Plus, minus or simplex, chosen on the macro. The offset is the band's usual one (600 kHz on 2 m, 1.6 MHz on 1.25 m, 5 MHz on 70 cm) unless **Offset** is set. |
| Remote base tone | the pattern, the tone, `#` | A standard CTCSS tone (`100*0#` or `1000#`); `0#` turns it off. |
| Remote base status | the pattern | Says whether it's on, and the frequency, shift and tone. |

**Allowed bands** (MHz ranges, `144-148, 222-225, 420-450` by default) limit
what it can be tuned to, on both the receive and transmit side of a shift.
Keep them within your license privileges. The frequency, shift, tone and mode
can also be set on the dashboard. **Send to the radio** sends them again if the
radio was tuned by hand.

## 4. Configuration (systemd EnvironmentFile)

```
sudo mkdir -p /etc/moreopenrepeater
sudo cp packaging/moreopenrepeater.env.example /etc/moreopenrepeater/env
sudo $EDITOR /etc/moreopenrepeater/env   # at minimum, set the AMI secret if using link.node_link
sudo chown root:moreopenrepeater /etc/moreopenrepeater/env
sudo chmod 640 /etc/moreopenrepeater/env
```

## Security: sign-in, users and HTTPS

Anyone who can reach the HTTP port and get past sign-in can reconfigure
the repeater (timers, audio, DTMF macros that key the AllStar link, and
so on). The installer turns sign-in on and listens on every interface by
default, so other devices on your LAN can open the dashboard at the Pi's
IP. Use `--localhost` (or `MOREOPENREPEATER_HOST=127.0.0.1`) if you want
it reachable only from the Pi itself.

**Sign-in.** Set `MOREOPENREPEATER_AUTH_USER`/`MOREOPENREPEATER_AUTH_PASSWORD`
in the env file. That account is always an admin and can't be edited from
the dashboard, so a lost users file never locks you out. Setting only one
of the two is treated as a typo and the service refuses to start. The
dashboard uses an HttpOnly session cookie (12 hours, revoked on sign-out,
cleared when the service restarts); scripts can use HTTP Basic
(`curl -u admin:... http://127.0.0.1:8000/api/status`).

**More users.** Admins can add accounts under **Tools → Users**, each with a
role:

| Role | Can |
| --- | --- |
| Admin | Everything, including managing users and reading the audit log |
| Operator | Change settings, macros, announcements, audio and recordings |
| Viewer | Look and listen only |

Passwords are stored as scrypt hashes in `data/users.json`. Role changes
and deletions apply to signed-in sessions immediately. Adding a user also
turns sign-in on if the env account isn't set; the first one must then be
an admin.

**API tokens.** For scripts and AI agents, an admin can create a named token
for any account (except listeners) at the bottom of **Tools → Users**. A
token acts with its user's role, so make a viewer account for anything that
only needs to look. The token is shown once. Only a hash is kept, in
`data/tokens.json`. Send it as a bearer token:

```
curl -H "Authorization: Bearer mor_..." http://moreopenrepeater.local:8000/api/status
```

Revoking a token, deleting its user or changing the user's role applies
straight away. Tokens can't manage users or other tokens, even an admin's,
and the audit log records changes as made by "user (token name)". Tokens
aren't included in backups, so make new ones after restoring onto a new Pi.

**AI agents (MCP).** The controller runs an MCP server at
`http://moreopenrepeater.local:8000/mcp` (streamable HTTP) for agents such as
Claude, Cursor or ChatGPT. Give the agent an API token. In Cursor or Claude
Desktop that's an entry like this in the MCP settings, and **Tools → Users →
Agent access** shows the same thing with this controller's address filled in:

```json
{
  "mcpServers": {
    "repeater": {
      "url": "http://moreopenrepeater.local:8000/mcp",
      "headers": { "Authorization": "Bearer mor_..." }
    }
  }
}
```

The agent can read the live status, the audio engine (receive level, carrier
detect, CTCSS), settings, activity, macros and the log (`recent_logs` with an
`after` cursor for live follow). With an operator's token it can also change
settings. Each tool calls the same HTTP API the dashboard uses, with the
agent's token, so the role checks and the audit log are the same as for curl.

Nothing a token does can make the repeater transmit until an admin turns on
**Let API tokens make the repeater transmit** under Agent access. That covers
sending the ID, dialing DTMF (which runs macros), playing announcements and
weather alerts, linking, starting or ending a net, phone calls and the
simulator, whether through MCP or the HTTP API. You're still the control
operator for anything that goes out. The switch is kept in
`data/agent-access.json`, apart from the settings, so a settings change,
snapshot or backup restore can't turn it on, and tokens can't change it.

Treat `/mcp` like the dashboard: only on a trusted path (the Pi itself,
Tailscale, or HTTPS behind a reverse proxy). Don't publish it on the open
internet. The endpoint turns off DNS-rebinding Host checks so LAN agents
can reach it by hostname; that only stays safe if the network path is
already trusted. Prefer a **viewer** token for read-only agents, keep
transmit off unless you need it, and revoke tokens you stop using.

**Audit log.** Every change made through the dashboard or API is recorded
with who made it (failed sign-ins included), along with DTMF commands
dialed over the air, under **Tools → Audit log**. Settings changes show the
old and new values. Request bodies aren't stored, so passwords never end up
in it. Entries are kept for a year in `data/audit.db`.

**HTTPS.** The service speaks plain HTTP, so on the LAN the password
crosses the network unencrypted (sign-in still stops strangers who don't
have it). For HTTPS, or access from off your LAN, pick one:

- **On the LAN:** open `http://<pi-ip>:8000` (the Pi's Wi-Fi or Ethernet
  address from `hostname -I`). That works with the default
  `MOREOPENREPEATER_HOST=0.0.0.0`.
- **Tailscale** (HTTPS off-site): on the dashboard, open **Tools → Remote
  access**. That page installs Tailscale, joins your tailnet (auth key or
  login link), and turns on Serve for the dashboard port. The address is
  `https://<pi-name>.<tailnet>.ts.net`, with a real certificate, and only
  your tailnet can reach it. Live status falls back to HTTP polling when
  Tailscale Serve can't upgrade a WebSocket (its HTTPS front speaks
  HTTP/2). Listen live may still need a LAN or SSH path until that works.
  From the shell instead: install Tailscale, then
  `sudo tailscale serve --bg 8000`.
- **Caddy reverse proxy** (for a public hostname pointing at the Pi, ports
  80/443 open): `sudo apt install caddy`, then put this in
  `/etc/caddy/Caddyfile` and `sudo systemctl reload caddy`:

  ```
  repeater.example.org {
      reverse_proxy 127.0.0.1:8000
  }
  ```

  Caddy gets and renews a Let's Encrypt certificate itself, and passes
  WebSockets (live status, Listen live) through without extra config. With
  a reverse proxy, you can set `MOREOPENREPEATER_HOST=127.0.0.1` so only
  Caddy on the Pi talks to the app.
- **SSH port forwarding** for occasional access:
  `ssh -L 8000:127.0.0.1:8000 pi@<pi>`, then open `http://localhost:8000`.

Behind a proxy on the same Pi, the session cookie is automatically marked
`Secure`: uvicorn trusts `X-Forwarded-Proto` from localhost by default.
If the proxy runs on another machine, set `FORWARDED_ALLOW_IPS` to its
address in the env file.

## 5. Install and start the service

```
sudo cp packaging/moreopenrepeater.service packaging/moreopenrepeater-update.* packaging/moreopenrepeater-tailscale.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now moreopenrepeater moreopenrepeater-update.path \
  moreopenrepeater-tailscale.path moreopenrepeater-restart.path
sudo systemctl status moreopenrepeater
```

Verify:

```
curl http://127.0.0.1:8000/api/status
journalctl -u moreopenrepeater -f      # systemd/stdout view
curl http://127.0.0.1:8000/api/logs?lines=50   # the app's own rotating log, same as the dashboard's Logs panel
```

## 6. Updates

This section is for the native install. The container install updates with `docker/update.sh`
(see **Updating** in `docs/docker.md`); its Updates page shows the running version and the command to run.

Releases come in three channels, so a change can be tried before it
reaches repeaters on the air:

| Channel | Branch | Gets |
| --- | --- | --- |
| Stable | `stable` | Releases that went through beta. **Default for any repeater on the air.** |
| Beta | `beta` | The next stable release while it's tested — use only on a test repeater. |
| Dev | `main` | Every change as soon as it's pushed, before any testing. |

A change lands on `main` (dev) first. Once its tests pass, the **promote**
GitHub Actions workflow (Actions tab, "Run workflow") moves `beta` up to it;
after it has run well on a test repeater, the same workflow moves `stable`
up to `beta`. It only promotes commits whose tests passed, and only forward.
From a terminal: `gh workflow run promote.yml -f channel=beta` (or
`channel=stable`). Each move of `stable` is also published as a GitHub
release, tagged by date (such as `v2026.10.02`), with notes listing the pull
requests merged since the last one.

### Keeping the native and container channels straight

There is one codebase (`main`) and the channels are pointers into it. `docker` is for the container install and can follow
`main` closely. `beta` and `stable` stay native-safe until the ADR 0009 gates are met, so the promote workflow refuses to move
`beta` to container-first code (a commit with `docker/compose.yaml`) unless `native_gates_met` is set.

A fix a native repeater needs now goes in as a small backport:

1. Land the fix on `main` as usual.
2. Open a backport PR against `stable` (branch it from `stable`, cherry-pick, and fix conflicts for what `stable` lacks).
   Say in the description what differs from the `main` PR. Tests must pass on `stable`.
3. Record it in `main` so history stays fast-forwardable: on a branch from `main`, run `git merge -s ours origin/stable` and
   open a PR. The repo only allows squash merges, so turn merge commits on for that one merge (a squash drops the link) and
   off again.

Without step 3 the next promotion of `beta` or `stable` is refused as a non-fast-forward.

### Before promoting beta to stable

Run the candidate on a **test** repeater on the beta channel long enough to
exercise what changed — not only unit tests. Before moving `stable` up:

- First key-up, hang time, courtesy tone and ID behave as before.
- DTMF macros, lockout clear and any new access mode you use (CTCSS, 1750 Hz)
  work with the radios you actually run.
- If you use AllStar, autopatch or EchoLink: a link up/down, a short phone
  call, and a hangup each succeed; AMI/SIP secrets stay non-world-readable.
- If you use API tokens or MCP: a viewer token can read status; transmit stays
  refused until Agent access allows it; `/mcp` is only reachable on your
  trusted path.
- Dashboard Updates still reports the channel, and an intentional bad update
  (or the CI rollback path) still restores the previous version.

To update, open the dashboard's **Updates** page (admins only). It shows the
installed version and what the chosen channel has that's new; pick a channel
and press **Update**. The repeater goes off the air for a minute or two, and
you may have to sign in again afterwards. If the new version doesn't start,
the previous one is put back and the page says so; the log of the last
update is on the same page and in `/var/lib/moreopenrepeater-update/update.log`.

How it works: the service can't update itself (it can't write the code), so
the page writes the chosen channel to `data/update-request`.
`moreopenrepeater-update.path` notices and starts
`moreopenrepeater-update.service`, which runs `scripts/update.sh` as root:
it stages the selected release's Python environment, then starts the service
with it and checks the dashboard API. The current environment is available
through `.venv-current`. The installer keeps the current and immediately
previous environments, along with a legacy `.venv` if present. If the
release fails the check, the updater restores the previous checkout,
environment, and service configuration. Progress is recorded in
`/var/lib/moreopenrepeater-update/status.json`.

### Automatic updates

The **Automatic updates** card on the same page installs new versions by
itself. Choose the hours (02:00 to 05:00 by default; a window that ends
before it starts runs past midnight), the days, and how long the repeater must
have been quiet first (15 minutes by default). Inside the window it checks the
repeater's channel at most every half hour, and updates only when nobody has
used the repeater, a linked station, a phone call or a net for that long. A
version that doesn't start is rolled back as usual and isn't tried again; the
next newer version is. Updates that fail before installing anything are
retried the next night. The card shows the next window and the last result,
the update alerts go out as for a manual update, and each automatic update is
in the audit log. It's off until you turn it on. The settings are in
`data/auto-update.json`.

From a terminal, run the installer again (add `--channel beta` to switch):

```
curl -fsSL https://raw.githubusercontent.com/gmisner/moreopenrepeater/main/scripts/install-pi.sh | sudo bash
```

For a manual installation using `.venv`, update by hand:

```
cd /opt/moreopenrepeater
sudo git pull
sudo .venv/bin/pip install -e .   # picks up any new/changed dependencies
sudo systemctl restart moreopenrepeater
```

## Backups

The dashboard's **Backup & restore** page (admins only) downloads a full
backup as a `.zip`. It holds the settings, DTMF macros, announcements, audio
clips, dashboard users, airtime statistics and the audit log, and optionally
the recordings. Restoring one on a fresh install brings all of that back;
recordings are added to any already there. The file includes the users'
password hashes, so keep it private.

The same page can save backups on the Pi itself, on demand or on a schedule
(every so many hours, keeping the newest few). They go in `backups/` in the
data directory unless `MOREOPENREPEATER_BACKUP_DIR` points elsewhere. An SD
card is the part of a Pi most likely to fail, so a USB drive or network share
is a better home:

```
sudo mkdir -p /mnt/usb/moreopenrepeater-backups
sudo chown moreopenrepeater: /mnt/usb/moreopenrepeater-backups
echo 'MOREOPENREPEATER_BACKUP_DIR=/mnt/usb/moreopenrepeater-backups' | sudo tee -a /etc/moreopenrepeater/env
sudo systemctl restart moreopenrepeater
```

If a scheduled backup fails (a full or unplugged drive), the page says so and
it tries again a minute later.

A backup doesn't include the env file (the built-in admin and the Asterisk
login) or Asterisk's own configuration, which holds the autopatch phone line.
Keep a copy of `/etc/moreopenrepeater/env` and `/etc/asterisk/` too.

## Support bundles

The dashboard's **Logs** page (admins) has **Download support bundle**. It
builds a `.zip` of recent controller and systemd logs, status, audio-engine
state, PortAudio/serial/CM108/mixer device inventory, receiver openings
(levels/DTMF), audio glitches, health/restart info, USB/sound-card/hidraw
snapshot and radio settings for troubleshooting configuration and audio —
without passwords, the env file, users, tokens or recordings. Share the zip
with whoever is helping you.

## Remote logging

Two ways for someone helping you (who may not manage the Pi) to follow the
controller log in real time:

**Pull — when they can reach the dashboard.** Give them a viewer API token
and a path onto the Pi (LAN, Tailscale, or Tailscale Serve). Their agent uses
MCP `recent_logs` with the `after` cursor, or `GET /api/logs/stream` (SSE)
with the same Bearer token. The Logs page itself tails over SSE.

**Push — when they can't reach the Pi.** On **Tools → Logs → Remote
logging**, paste the HTTPS ingest URL they give you (optional Bearer token),
pick a minimum level, and turn **Ship logs to a helper** on. The controller
POSTs a JSON array of events (Axiom's ingest shape):

```json
[
  {
    "_time": 1730000000.0,
    "seq": 12,
    "level": "WARNING",
    "message": "…",
    "callsign": "W1AW",
    "source": "moreopenrepeater"
  }
]
```

For [Axiom](https://axiom.co): create a dataset, create an **API token**
(`xaat-…`, ingest permission — not a personal `xapt-` token), then use the
**edge** ingest URL for the region that holds the dataset (not `api.axiom.co`):

- US East: `https://us-east-1.aws.edge.axiom.co/v1/ingest/<dataset>`
- EU Central: `https://eu-central-1.aws.edge.axiom.co/v1/ingest/<dataset>`

Query with APL, e.g. `['dataset'] | where level == "WARNING"`.

Off by default. The URL and token live in `data/log-shipping.json` only —
not in backups or `GET /api/config`. Use **Send test** after saving. Turn it
off when the session is over.

## Alerts

The dashboard's **Alerts & health** page (admins only) sends a message when
the repeater needs attention:

- it started again after a crash or a power cut, with roughly how long it was
  off the air (it tells the two apart by whether the Pi rebooted);
- the stuck-carrier lockout engaged, and when it cleared;
- an update failed or was rolled back (and when one succeeded);
- the CPU passed the temperature limit (80 °C unless you change it), or the Pi
  reported under-voltage or throttling;
- live audio stopped for more than a minute, or the CM108 interface was unplugged
  (when it reappears, auto-recovery reopens it — no service restart needed);
- a **site sensor** (battery, cabinet temperature, and so on) crossed its high
  or low threshold — see **Site sensors** below.

It sends by [ntfy](https://ntfy.sh) (free push notifications to a phone app),
a Telegram bot, email, or a webhook (Slack and Discord webhook URLs work as
they are). "Send a test alert" tries every one that's set up. Each problem is
sent once when it starts and once when it's over, the same alert isn't sent
again within half an hour, and no more than a dozen go out an hour; a crash
loop sends one alert, then a count. Every alert is listed on the page and in
the audit log.

The settings, tokens and passwords included, are kept in `data/alerts.json`,
readable only by the service. They aren't part of the settings the dashboard
reads back, or of backups, so set them up again after restoring onto a new
card. Alerts need the internet; a repeater without it can still show its
health on the page.

The page also shows the CPU temperature, power and throttling flags, and how
much has been written to the SD card.

## SD card

Dead SD cards are the usual way an unattended Pi dies: constant small writes
wear them out. Out of the box the controller keeps its own writes small. Its
databases use a write-ahead log without a sync per change, airtime
statistics are written once a minute, and the settings file is only written
when you save. Logs are the biggest remaining writer, and reinstalling with
`--protect-sd` keeps them in memory:

```
curl -fsSL https://raw.githubusercontent.com/gmisner/moreopenrepeater/main/scripts/install-pi.sh | sudo bash -s -- --protect-sd
```

That keeps the system journal in memory (`/etc/systemd/journald.conf.d/60-moreopenrepeater.conf`),
and the controller's own log in `/run/moreopenrepeater`. Both start afresh at
every reboot, so after a power cut the reason for it is gone. The crash and
power-cut alerts above are what's left. The choice is remembered by later
installs and updates; `--no-protect-sd` undoes it.

A read-only root filesystem (Raspberry Pi OS's overlay file system) would
protect the card further, but updates install into `/opt`, so they'd vanish
at the next reboot; it isn't offered. A swap file on the card
(`dphys-swapfile`) also writes to it; newer Raspberry Pi OS releases swap to
compressed memory instead. Use a good card (an "endurance" or A1/A2 one),
keep backups on a USB drive (see [Backups](#backups)), and the **Alerts &
health** page shows how much has been written to the card since boot and
over its life.

## Watchdog

The service tells systemd it's alive every 15 seconds, but only while the
controller's timers are running and, when live audio is on, the audio engine
is still processing sound. If either stalls for 10 seconds, it stops telling
systemd, and after 30 seconds systemd restarts it. Before giving up, the
controller unkeys the transmitter (a CM108 interface would otherwise hold its
PTT pin wherever it was), and after the restart an alert says which part
stopped. The service also unkeys the CM108 when it starts.

That covers the controller hanging. For the whole Pi hanging, the installer
turns on the Pi's hardware watchdog (`RuntimeWatchdogSec=15s` in
`/etc/systemd/system.conf.d/60-moreopenrepeater-watchdog.conf`), so the Pi
reboots if systemd itself stops responding. It leaves the setting alone if
something else has already set it. The **Alerts & health** page shows whether
both watchdogs are on.

## Stuck-carrier lockout

Interference, a stuck microphone or a desensed receiver makes a repeater
time out again and again, sending the timeout tone over and over. After 3
timeouts within 15 minutes (a carrier that never drops counts again every
timeout period) the controller stops repeating. IDs still go out, as the
rules require. The dashboard shows a "Locked out" banner. It clears by itself
once the channel has been quiet for a minute, or with the banner's **Clear
lockout** button, or with a DTMF macro (the "Clear a stuck-carrier lockout"
action). The numbers are on the **Timing** page; 0 timeouts turns the lockout off.
Lockouts are counted on the Activity page and send an alert.

## Repeaters without internet

The repeater itself never needs the internet. These optional features do, and each
one is off until you turn it on:

- **APRS beaconing** and the **APRS map** connect to an APRS-IS server
  (`rotate.aprs2.net` by default). The map only receives. If the connection
  drops, it retries (backing off to every two minutes), and the APRS map page says it isn't
  connected. With no internet at all, you can point the APRS server setting at a
  local APRS-IS server (for example `aprsc` fed by your own RF iGate).
- **Map tiles** come from OpenStreetMap, loaded by the browser, not the Pi. If the
  browser can't reach them, the map shows range rings on a plain background.
  Clear the "Map tiles" setting to always use that, or point it at a tile server
  on your own network.
- **Weather alerts** come from `api.weather.gov` (US only). Alert areas on the
  map need one extra request per affected NWS zone, and only when the map is on.

`data/aprs.db` holds the stations the map has heard. It's safe to delete; it
refills as new reports arrive.

## Still not covered here

- **Live audio and interfaces.** Automated tests use synthetic audio and Mac
  loopback only (**simulation**). Maintainer **field** notes cover CM108 PTT
  and audio through Digirig Lite on a Pi 4 ([troubleshooting Digirig +
  HT](troubleshooting-digirig-ht.md), [known-working
  configs](known-working-configs.md)); other presets (generic dongle, DMK URI,
  AIOC, SVXLink GPIO) follow the same driver code but are not all re-tested on
  air by the project. Header-pin PTT/COS has been exercised with `pinctrl`, not
  signed off on every wiring combo. Expect to tune VOX and TX gain on first
  key-up, run `scripts/cm108_check.py` before on-air use, and watch the Radio
  interface card's **audio glitches** count (dropped or late blocks).
- **CPU headroom on the smallest supported Pi.** On a Pi 3B+,
  `scripts/benchmark_audio.py` (synthetic blocks, no sound card) has measured
  about 4 ms mean per 20 ms block and p99 under 6 ms (~30% of the budget). The
  script labels p99 below 25% as **OK** and up to 60% as **TIGHT** — so those
  numbers are workable but leave limited margin for the web UI, Piper, and the
  rest of the system. A desktop Chromium session on the Pi still competes for
  CPU; see
  [On-Pi Chromium](#on-pi-chromium-stuck-nav-high-load-audio-glitches)
  above. GPIO and linked-radio status are pushed over the status socket,
  the service is niced above the desktop, and live-meter rate is a
  per-browser preference (Smooth / Balanced / Light).
- AllStarLink audio (the node's `rxchannel` over USRP) is set up separately;
  see [allstar.md](allstar.md).

### Separate primary RX and TX AIOCs (experimental)

For a full-duplex repeater with one radio on each of two AIOCs (or CM108s), give each interface its own persistent udev name and
set `MOREOPENREPEATER_CM108_HIDRAW` (transmit) and `MOREOPENREPEATER_RX_CM108_HIDRAW` (receive) in
`/etc/moreopenrepeater/env`. Never use `/dev/hidrawN` for these. The steps, the failure behavior and the checks to make before
going on the air are in [two-aioc-repeater.md](two-aioc-repeater.md).
