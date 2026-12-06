# Digirig receive audio: HTs and the Yaesu FTM-7250 EXT SP jack

Short operator note for [#440](https://github.com/gmisner/moreopenrepeater/issues/440).
If a Digirig radio **transmits fine but never relays what it hears**, start
with the in-app troubleshooter: **Audio → Troubleshoot link / Digirig**. The
notes below cover the wiring mistake behind most "dead Digirig RX" verdicts.

## TX and RX are different wires

A Digirig talks to the radio over two separate audio paths:

| Direction | Digirig side | Radio side |
|-----------|--------------|------------|
| TX (MOR → radio) | playback → mic pin, plus PTT (CM108 GPIO or serial RTS/DTR) | mic input |
| RX (radio → MOR) | sound card capture | speaker / EXT SP output |

So **Key TX** and **Test ID** working proves only the TX path. The receive wire
can be unplugged, on the wrong jack, or turned down to nothing, and TX still
sounds perfect. The troubleshooter's **TX** and **RX** steps check them
separately for that reason.

"I can hear the radio" doesn't prove anything either: the radio's internal
speaker is a different output from the one wired into the Digirig.

## Baofeng-class HTs (Digirig Lite)

The Kenwood-style two-pin plug carries both paths. RX comes from the
**speaker** pin, so the HT's **volume knob sets the level MOR receives**. With
the volume at minimum, MOR sees digital silence (about −90 dBFS or lower) even
though the HT is receiving. Set the volume about halfway, then tune the
**Mic** level on Audio → Sound card levels.

## Yaesu FTM-7250 (and similar mobiles)

- **RX for the Digirig comes from the rear EXT SP jack.** EXT SP follows the
  **VOL** knob, and plugging into it **mutes the internal speaker**. A quiet
  radio is expected once the Digirig is connected.
- The rear **DATA** jack is **for firmware/cloning only** on this radio. It does
  not carry receive audio for packet or repeater use. Wiring the Digirig's
  receive line to DATA gives digital silence.
- TX audio and PTT go through the **mic** connector. Getting that right
  still doesn't make RX work: check EXT SP separately.
- Turn **VOL** up from minimum. EXT SP at minimum volume reads as a dead
  Digirig.

## What the troubleshooter reports

| Verdict | Usually means |
|---------|---------------|
| `dead_digirig_rx` | Input is digital silence (≤ −90 dBFS): RX cable off or on the wrong jack (DATA instead of EXT SP), or volume at minimum |
| `rx_ok_cos_closed` | Audio arrives but carrier detect never opens: VOX threshold, required CTCSS tone, or COS wiring |
| `cos_ok_no_peer_tx` | Carrier detect opens but the other radio never keys: its PTT method or wiring, a timeout, or it was receiving at the time |
| `roles_swapped` | The local and linked sound devices are assigned to the wrong radios |
| `healthy` | Receive, carrier detect and the other radio's transmitter all worked |
| `inconclusive` | A step was skipped, or RF never went into the radio under test |

The **Raw sample** button on the Idle step briefly stops that radio's audio and
records its sound card directly, the same check as `arecord` over SSH, then
reopens the audio. It refuses while that radio is transmitting. In the split
API/core deployment it isn't available (503); use the live idle levels instead.

## See also

- [Digirig Lite + HT field notes](troubleshooting-digirig-ht.md)
- [Known-working configs](known-working-configs.md)
