# Arc ↔ Meshtastic telemetry bridge

Status: discovery. Parent [#393](https://github.com/gmisner/moreopenrepeater/issues/393),
ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) (Meshtastic is **not** a
voice path).

Goal: optional, default-off bridge that maps Meshtastic **telemetry / position**
into Arc `telemetry.report` (and never into media or PTT).

## Non-goals

- Voice, KEYUP, talkgroups, or DTMF over Meshtastic
- Blocking the core audio / GPIO path on serial or TCP I/O
- Requiring the `meshtastic` PyPI package on every install (optional extra later)
- GMRS wireline voice (unchanged refuse)

## What Meshtastic exposes (client API)

Official Python client (`pip install meshtastic`):

- Transports: serial (`/dev/ttyUSB*`), TCP (default port **4403**), BLE
- PubSub topics: `meshtastic.receive.position`, `meshtastic.receive` (incl.
  `TELEMETRY_APP`), `meshtastic.node.updated`
- Device metrics often include battery %, voltage, channel utilization, air
  util TX, uptime; environment / power metrics via other telemetry types
- Framing on stream transports: `0x94 0xC3` + 16-bit length + protobuf ≤512 B

Source of truth: [Meshtastic Python docs](https://meshtastic.org/docs/development/python/),
[Client API](https://meshtastic.org/docs/development/device/client-api/).

## Mapping to Arc

Arc already defines `TelemetryReport` / `TelemetryReading` in
`contracts.arc` (CBOR on the wire when sent to peers).

| Meshtastic | Arc `telemetry.report` |
| --- | --- |
| Node position lat/lon | `latitude` / `longitude` |
| Short status / user longName (truncated) | `status_text` (≤120) |
| `device_metrics.battery_level` | reading `battery_pct` (%) |
| `device_metrics.voltage` | reading `voltage` (V) |
| `device_metrics.channel_utilization` | reading `channel_util_pct` |
| `device_metrics.air_util_tx` | reading `air_util_tx_pct` |
| `device_metrics.uptime_seconds` | reading `uptime_s` |
| Environment / power fields | extra readings with snake_case names (≤32) |

Outbound Arc telemetry still goes through the existing Arc signaling plane
when a peer session exists; the bridge **does not** invent a second media
path.

## Placement (proposed)

Mirror ADR 0011 Arc placement:

- **API-side optional module**, default off (`arc_meshtastic_enabled` or a
  dedicated facet — exact keys deferred to scaffold PR).
- Poll / subscribe on a background thread or asyncio task; bounded queue;
  drop-with-counter if full (same observability rules as Arc).
- Core / GPIO / PTT never import Meshtastic.
- Failure of serial/TCP must not stall repeating.

## Phased delivery

| Phase | Deliverable |
| --- | --- |
| 0 | Research note + `contracts.arc_meshtastic` mapper → `TelemetryReport` (no hardware / no API import of `contracts.arc`) |
| 1 (landed) | `arc_meshtastic_*` config + `GET /api/arc/meshtastic` / nested under `GET /api/arc`; no radio open |
| 2 | Optional `meshtastic` extra; TCP/serial connect; map into local status only |
| 3 | When Arc peer up, emit `telemetry.report` CBOR (rate-limited) |

## Risks

- License / dep weight of `meshtastic` + protobuf stack on Pi images
- RF band confusion: Meshtastic LoRa ≠ Arc UDP backhaul; keep UI copy clear
- Node ID / callsign privacy — redact by default in logs (Arc observability rules)

## Open questions for maintainer

- [ ] Prefer TCP (LAN node) vs USB serial as the default first transport?
- [ ] Ship `meshtastic` as an optional extra or document host-side only?
- [ ] Should bridge telemetry appear on the Arc dashboard status card in phase 2?
