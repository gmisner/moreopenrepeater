# Arc contracts (site-to-site)

Status: draft. ADR [0010](../adr/0010-arc-inter-repeater-protocol.md), issue #393.
Implemented as plain data in `contracts.arc`. **Nothing in production imports
it yet**, so core / audio / PTT are unchanged.

Research wire sketch: [custom-repeater-protocol.md](../research/custom-repeater-protocol.md) §2b.

## What is defined

| Piece | Where | Notes |
| --- | --- | --- |
| Binary common + media framing | `ArcMediaPacket`, `parse_media_packet` | `ARC1` eye, 32-byte header before payload |
| Signaling messages | `SessionHello` / `Accept` / `Reject`, `Link*`, `Talkgroup*`, `PresenceAnnounce`, `TelemetryReport` | Discriminated on `method` |
| JSON Schema | [schema/arc_signal.v1.json](schema/arc_signal.v1.json) | Generated; debug/fixture shape |
| GMRS voice refuse | `voice_link_allowed`, validators on `LinkConnect` / `tg.join` | Matches ADR 0010 |

## Wire reminder

- **Media plane:** binary only (no JSON/CBOR in the audio loop).
- **Control / presence / telemetry:** same logical maps; **CBOR on the wire**,
  JSON for fixtures and debug (`model_dump_json`).
- Relays see ciphertext after handshake; they never own PTT.
- Local core still decides whether remote `keyup` keys RF.

## Spikes (still not production)

| Spike | What it proves |
| --- | --- |
| `spikes/arc_lan_loopback_spike.py` | Clear media + signaling round-trip on localhost |
| `spikes/arc_secure_lan_spike.py` | Noise XX handshake + AEAD media (`ENCRYPTED`); LPCM LAN stand-in for the Opus payload slot |
| `spikes/arc_noise_xx.py` | Spike-only Noise_XX_25519_ChaChaPoly_SHA256 helper (`cryptography`) |

## Not done yet

CBOR encode helper, relay protocol, vetted/OpenArc Noise library, real Opus
encode, production Arc module, or any GPIO/PTT path.
