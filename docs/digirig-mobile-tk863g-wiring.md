# Digirig Mobile + Kenwood TK-863G wiring

Homebrew audio/PTT cable for a **Kenwood TK-863G** (including the **-1**
variant) on a **Digirig Mobile**. Digirig does not sell a store cable for this
radio; the closest documented family is the TK-780 / TK-880 / TK-7180 /
TK-8180 mic+speaker build.

Official wiring diagram **MOR-WIRING-001** (Rev D): Digirig-style Y-cable —
one AUDIO TRRS splits into **Cable A** (front mic J501) and **Cable B**
(rear speaker), with continuous conductors W1–W4 to the pins. Kenwood does
not publish wire colors for J501 — build and verify by pin number and
continuity.

![MOR-WIRING-001 Digirig Mobile to TK-863G wiring diagram](images/digirig-mobile-tk863g-wiring.svg)

Download: [MOR-WIRING-001.pdf](images/digirig-mobile-tk863g-wiring.pdf) ·
[PNG](images/digirig-mobile-tk863g-wiring.png)

Sources:

- [TK-863G service manual](https://manuals.repeater-builder.com/Kenwood/tk/TK-863/TK-863G.pdf)
  (control-unit connector **J501**: MBL, PSB, GND, PTT/TXD, ME, MIC, HOOK/RXD, CM)
- [Digirig Mobile getting started](https://digirig.net/getting-started-with-digirig-mobile/)
  (black **audio** TRRS; PTT by serial **RTS**)
- [Digirig forum: TK-780/880 family cable](https://forum.digirig.net/t/cables-for-kenwood-tk-780-tk-880-tk-7180-tk-8180/4802)
- [Digirig compatibility note for TK-863G](https://digirig.net/digirig-transceiver-compatibility/)

## Digirig Mobile TRRS (audio jack)

Plug the radio cable into the black socket labelled **audio**. Leave the
**serial** socket empty for this build — serial is only needed if you use CAT
or programming, not for mic/speaker/PTT audio.

| TRRS contact | Digirig name | Direction |
| --- | --- | --- |
| Tip | `RIG_AFOUT` | Radio speaker → Digirig capture |
| Ring 1 | `RIG_AFIN` | Digirig playback → radio MIC |
| Ring 2 | `RIG_PTT` | Digirig PTT switch → radio PTT |
| Sleeve | `GND` | Common ground |

Digirig Mobile asserts `RIG_PTT` from the CP2102 **RTS** line. In More Open
Repeater, set PTT to **serial / RTS** on that Digirig's `/dev/serial/by-id/…`
device — not CM108 GPIO (that preset is for Digirig Lite).

## TK-863G front mic jack (J501)

Kenwood numbers this modular jack differently from Ethernet RJ-45. Confirm
pin 1 on the radio before soldering.

| Pin | Name | Wire to Digirig |
| --- | --- | --- |
| 1 | MBL (mic backlight) | leave open |
| 2 | PSB (+13.6 V switched) | **do not connect** |
| 3 | GND | sleeve (`GND`) |
| 4 | PTT / TXD | ring 2 (`RIG_PTT`) |
| 5 | ME (mic ground) | sleeve (`GND`) |
| 6 | MIC | ring 1 (`RIG_AFIN`) |
| 7 | HOOK / RXD | leave open |
| 8 | CM (mic data) | leave open |

PTT is active-low to ground. Do not feed Digirig from PSB.

## Rear speaker jack

| Contact | Wire to Digirig |
| --- | --- |
| Tip (speaker audio) | tip (`RIG_AFOUT`) |
| Sleeve (ground) | sleeve (`GND`) |

Speaker level is set with the radio volume control and the Digirig **Mic**
capture level in the dashboard. Turn **Auto Gain Control** off.

## More Open Repeater settings

For a Digirig Mobile on the linked radio (or the local radio):

1. Audio devices: that Digirig's USB Audio Device for input and output.
2. Carrier detect: **VOX** unless you have a separate COS wire.
3. PTT: **serial**, line **RTS**, device the Digirig Mobile CP2102
   (`ls -l /dev/serial/by-id/`).
4. Announcements that should air on the link need **Also play on linked
   radio** checked.

Example config fragment after login:

```bash
curl -sS -b "$COOKIE" -X PUT http://127.0.0.1:8000/api/config \
  -H 'Content-Type: application/json' \
  -d '{
    "link_radio_ptt": "serial",
    "link_radio_ptt_serial_device": "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller-if00-port0",
    "link_radio_ptt_serial_line": "rts",
    "link_radio_ptt_polarity": "high",
    "link_radio_cos": "vox"
  }'
```

Replace the `by-id` path with the one on your Pi.

## Checks before going on the air

1. Continuity: Digirig tip ↔ speaker tip; ring1 ↔ J501 pin 6; ring2 ↔ J501
   pin 4; sleeve ↔ J501 pins 3 and 5 and speaker sleeve. No continuity from
   any Digirig contact to J501 pin 2 (PSB).
2. Idle link/local `rx_db` near the noise floor with the radio squelched.
3. Play a test announcement with **on linked radio** enabled and confirm a
   real carrier **and** speech on a second receiver.
4. Key RF into the link frequency and confirm `receiving` with speech levels
   roughly −25…−8 dBFS, not a stuck low-frequency tone.

## Related

- [CM108 bare-dongle wiring](cm108-wiring.md)
- [Digirig Lite + HT field notes](troubleshooting-digirig-ht.md)
- [Link radio](raspberry-pi.md#link-radio)
