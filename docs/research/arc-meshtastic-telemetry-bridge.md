# Arc ↔ Meshtastic telemetry bridge

Status: phase 3 landed (TCP default + peer emit). Parent
[#393](https://github.com/gmisner/moreopenrepeater/issues/393),
ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) (Meshtastic is **not** a
voice path).

Goal: optional, default-off bridge that maps Meshtastic **telemetry / position**
into local Arc status (and later into Arc `telemetry.report` — never into media
or PTT).

## Non-goals

- Voice, KEYUP, talkgroups, or DTMF over Meshtastic
- Blocking the core audio / GPIO path on serial or TCP I/O
- Requiring the `meshtastic` PyPI package on every install
- GMRS wireline voice (unchanged refuse)

## What Meshtastic exposes (client API)

Official Python client (`pip install moreopenrepeater[meshtastic]` / `meshtastic`):

- Transports: serial (`/dev/ttyUSB*`), TCP (default port **4403**), BLE
- Node info includes `deviceMetrics`, `position`, `user`
- Framing on stream transports: `0x94 0xC3` + 16-bit length + protobuf ≤512 B

## Mapping to Arc

Arc already defines `TelemetryReport` / `TelemetryReading` in
`contracts.arc` (CBOR on the wire when sent to peers). Phase 2 keeps a plain
status dict locally; phase 3 will use `contracts.arc_meshtastic` to emit.

| Meshtastic | Local status / Arc `telemetry.report` |
| --- | --- |
| Node position lat/lon | `latitude` / `longitude` |
| Short status / user longName (truncated) | `status_text` (≤120) |
| `device_metrics.battery_level` | `battery_level` / reading `battery_pct` |
| `device_metrics.voltage` | `voltage` |
| `device_metrics.channel_utilization` | `channel_utilization` |
| `device_metrics.air_util_tx` | `air_util_tx` |
| `device_metrics.uptime_seconds` | `uptime_seconds` |

## Placement

- API-side optional module (`api.arc_meshtastic_bridge`), default off
- Background daemon thread; poll ~30 s; failures set `error` and retry
- Core / GPIO / PTT never import Meshtastic

## Phased delivery

| Phase | Deliverable |
| --- | --- |
| 0 | Research note + `contracts.arc_meshtastic` mapper |
| 1 | `arc_meshtastic_*` config + status endpoints |
| 2 (landed) | Optional `[meshtastic]` extra; **TCP default** (+ serial); local status |
| 3 (landed) | When Arc peer session up, emit encrypted `telemetry.report` CBOR (`arc.signal` AD), ~60 s |

## Maintainer picks

- [x] Prefer **TCP** (LAN node) as the default first transport; serial remains optional
- [x] Ship `meshtastic` as an **optional extra** (`moreopenrepeater[meshtastic]`)
- [x] Bridge telemetry on the Arc dashboard status card (UI follow-up)

## Install

```bash
pip install 'moreopenrepeater[meshtastic]'
```

Then set `arc_meshtastic_enabled`, `arc_meshtastic_host` (and optional port;
default 4403). Transport defaults to `tcp`.
