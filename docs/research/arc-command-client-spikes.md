# ARC Command client — spike and threat notes (#523)

Status: research companion to draft [arc-command-client.md](../contracts/arc-command-client.md).
Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521). ADR
0017 product shape is accepted; this note records **unknowns and validation plans**
before normative protocol freeze.

## Apple background PTT (unknowns)

| Topic | Risk | Tracking |
| --- | --- | --- |
| Push-to-talk entitlements, accessory routes, suspend while keyed | TX stuck “armed” in UI without RF, or RF without visible grant | [#533](https://github.com/gmisner/moreopenrepeater/issues/533), [#530](https://github.com/gmisner/moreopenrepeater/issues/530) |
| Background RX + scan mix | CPU/battery; iOS may suspend hub streams | #532 |
| Crash mid-hold | Must unkey at site; client must not auto-resume TX | RF fail-safe spike #530 |

Contract stance until spikes pass: **no confirmed TX UI** without hub `tx.decision`
`granted`; lease revoke on disconnect; `wire_nonce` on every TX edge.

## Multi-channel monitoring cost

| Layer | Concern |
| --- | --- |
| Handset | N Opus decoders, scan switching, Bluetooth route changes |
| Command Hub sidecar | N upstream streams per client; fan-in from M sites |
| MOR site | Existing `MAX_AUDIO_STREAMS` discipline for PWA Listen — separate pool for Command |

Bench plan (simulation first): profile hub CPU/RAM vs `(clients × monitored_channels)` on
Pi-class hardware; define soft caps in hub policy before normative limits.

## RF policy containment

Inherits [arc-threat-model.md](arc-threat-model.md) and ADR 0010/0011:

- Handsets never bypass GMRS wireline refuse or `arc_accept_dtmf_from_link` defaults.
- Hub adapter is not a gateway that re-encrypts Arc into cleartext on the internet without
  operator intent; site credentials stay on hub/server, not on phone.
- Relay compromise model for **client TLS** is separate from `ARCR`; hub is a trusted
  compute base for operator sessions (like dashboard login today).

Fail-safe checklist for implementation PRs (not this contract PR):

1. Disconnect → revoke lease → site unkeys.
2. Replay `tx.request` → deny, no RF.
3. Expired `deadline` → drop unkeyed.
4. Core/API down → local repeating continues; Command TX unavailable.

## Opus-on-Pi benchmark plan

Before freezing `media_profile` defaults ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)):

| Metric | Method |
| --- | --- |
| Encode/decode latency (p50/p95) | Sidecar loopback, 20 ms frames, opus_nb + opus_wb |
| Glitch rate under load | Simultaneous PWA Listen + N Command RX streams |
| CPU/RAM | `scripts/` or spike harness on Pi 4/5 with same image as production |

Gate: if p95 one-way audio delay or CPU exceeds thresholds TBD by maintainer, keep
PCM compatibility path in negotiation and document degraded mode in hub welcome.

## Open protocol questions (maintainer / protocol owner)

Posted on [#523](https://github.com/gmisner/moreopenrepeater/issues/523) for approval before normative freeze:

1. Client media transport: WebRTC vs WebSocket binary vs QUIC — single choice for v1?
2. Operator auth to hub: OIDC, mutual TLS, or dashboard-token bridge ([#525](https://github.com/gmisner/moreopenrepeater/issues/525))?
3. `active_speaker_ref` encoding and privacy (callsign vs opaque id)?
4. Hub staleness thresholds for `ChannelState.stale` vs `offline`?
5. Maximum lease wall and heartbeat constants in production (draft uses 300 s wall, 2 s interval, 2 misses)?
6. Multi-hub: stickiness cookie vs DNS vs explicit hub picker in `client.hello`?