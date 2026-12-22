# A repeater with two AIOCs (separate receive and transmit radios)

This is for a full-duplex repeater built from two radios, each on its own AIOC (or CM108-family
interface), instead of one radio on one interface ([#613](https://github.com/gmisner/moreopenrepeater/issues/613)).

```
RX radio (repeater input frequency)
  | AIOC #1: receive audio + COS
  v
MoreOpenRepeater (repeater mode)
  | AIOC #2: transmit audio + PTT
  v
TX radio (repeater output frequency)
```

It is not the Linked Radio feature. Linked Radio is a second, separate radio that the repeater links to.
Here both radios are the repeater itself, and the repeater still has all of its normal timing, access control,
IDs, time-outs and courtesy tones.

**Status: experimental.** The software side is covered by automated tests and a simulated bench. It has not yet
been run on the air with two real AIOCs, so do the checks at the end of this page with the antennas off before
you rely on it. RF isolation, duplexer and filter requirements are about your site, not this software.

## What changes, and what does not

- The **RX interface** supplies the receive audio and the carrier detect (COS).
- The **TX interface** takes the transmit audio and the PTT.
- Each interface is found by its **USB identity**, never by a `/dev/hidrawN` number, which can change when
  USB re-enumerates.
- The sound card for each side follows the same USB identity. The sound device names saved in the dashboard are
  not used while this is on.
- It is chosen when you install, not on the dashboard. The Audio page shows which interface is which, read only.
- One interface (or one radio) stays exactly as it was. Nothing changes unless you turn this on.

## Docker install

Do this with the core stopped and with RF safe: antennas off or dummy loads on both radios.

1. Stop the core: `docker compose stop core`.
2. Plug in both AIOCs and list them: `./setup.sh --list-interfaces`. Each line ends with the ID to use.
   Two AIOCs of the same model often share one serial number (many are `00000000`). The list then shows a
   `port:1-1.3` style ID for each. Use those, and keep each AIOC in its own USB port from then on.
3. Run `./setup.sh --split-repeater RX_ID TX_ID`, with the receive interface first.

That installs one udev rule for each interface, names them `/dev/mor-repeater-rx` and `/dev/mor-repeater-tx`,
points the core at them in `.env`, and turns on `compose.split-repeater.yaml`. It starts nothing. It refuses if
the two IDs match, if either name does not exist afterward, if both names lead to one device, or if an ID is
already used for the link radio or the packet radio.

4. Check the names: `ls -l /dev/mor-repeater-*`. They should be two different `hidraw` devices.
5. Start the core with a plain `./setup.sh`. It checks both names again before it starts anything.

The core only gets the two devices it was told about. The link radio's interface stays off in this mode unless
you map a third interface for it.

**Going back to one interface:** `./setup.sh --no-split-repeater`. It removes the overlay, the two rules and the
settings, and puts back any `MOR_PTT_HIDRAW` you had before. The radios and wiring are not touched.

## Raspberry Pi install (no Docker)

Create two persistent udev names the same way (one rule per AIOC, matched on serial number or USB port), then
set both in `/etc/moreopenrepeater/env` and restart the service:

```
MOREOPENREPEATER_CM108_HIDRAW=/dev/mor-repeater-tx
MOREOPENREPEATER_RX_CM108_HIDRAW=/dev/mor-repeater-rx
```

Both must be real paths to two different, uniquely identified interfaces. Do not use `/dev/hidrawN`, and do not use
`auto`. In this mode the link interface defaults to off. To go back, delete the RX line and set the TX line back
to what it was.

## On the dashboard

On Audio & tones, set the carrier detect to **This radio's CM108 COS** and PTT to **CM108**, and on Timing choose
the repeater node. The Radio interface card shows the RX and TX control interfaces and the sound devices actually
in use. The Sound levels card works on those same devices, and says so if the audio is not open yet instead of
guessing a card.

## What happens when something goes wrong

| What happened | What the repeater does |
| --- | --- |
| Start with an interface missing, a name that leads to no interface, or two names for one interface | The core refuses to start and the log says why. Nothing is keyed. |
| The receive AIOC is unplugged or resets | Carrier detect reads as closed, so the transmitter unkeys within about a second. It is logged once, the Audio page shows "Receiver interface not responding", and (native installs) an alert says the receiver interface disappeared. When it is plugged back in it is reopened by its USB identity. **In Docker, restart the core after a replug** (`docker restart moreopenrepeater-core-1`): the container keeps the device node it was started with, and the interface usually comes back under a different `hidraw` number. Until then the repeater will not repeat, but nothing is keyed. |
| The transmit AIOC is unplugged or resets | PTT fails and shows as a PTT error, as it does with one interface. It is reopened by identity when it returns. |
| A name starts leading to a different interface | That interface is never opened or written to, so the wrong radio is not keyed. |
| A sound card for one side cannot be matched to its interface | The audio engine does not start on a default card. It reports the error. |

## Check before it goes on the air

With both radios off the air, work through these in order:

1. The dashboard shows the RX control interface and the TX control interface as two different paths.
2. Make the RX radio hear a signal. The carrier indicator and the RX level move, and **only** the TX radio's PTT
   line asserts (look at it with a meter or a test lamp, or the TX radio's TX light into a dummy load).
3. The RX radio's PTT line never asserts.
4. Audio heard by the RX radio comes out of the TX radio, and the TX radio never feeds back into the RX radio's audio.
5. Pull the RX AIOC's USB cable while a carrier is present. The TX radio unkeys within about a second. Plug it back in and
   the repeater hears again without a restart. Repeat with the TX AIOC.
6. Reboot, and again unplug and replug both AIOCs in the other order. The same radio is still the receiver and the
   same one is still the transmitter.
7. Check the ID, time-out and courtesy tone as you would for any repeater.

## Not done yet

- Choosing the RX and TX interfaces from the dashboard. For now it is the install step above.
- Trial on the air with two real AIOCs, and a re-enumeration test on real hardware. The tests simulate both.
