# ARC Command client — spike and threat notes (#523)

Status: companion to frozen draft [arc-command-client.md](../contracts/arc-command-client.md)
(maintainer protocol freeze on PR [#545](https://github.com/gmisner/moreopenrepeater/pull/545)).
Parent epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521).

Open protocol questions on #523 are **closed** — decisions are in the contract doc.
Remaining work is **validation**, not wire selection.

## Apple background PTT

| Topic | Risk | Tracking |
| --- | --- | --- |
| PTT entitlements, accessory routes, suspend while keyed | TX UI/RF mismatch | [#533](https://github.com/gmisner/moreopenrepeater/issues/533), [#530](https://github.com/gmisner/moreopenrepeater/issues/530) |
| External PTT accessory lab bridge (no production HID/BLE) | Stuck TX on disconnect; grant bypass | [#538](https://github.com/gmisner/moreopenrepeater/issues/538) — [external-ptt-accessory-lab.md](../arc-command/external-ptt-accessory-lab.md) |
| Background RX + WebRTC multi-stream | CPU/battery; iOS suspend | [#532](https://github.com/gmisner/moreopenrepeater/issues/532) |
| Crash mid-hold | Must unkey; no TX resume after reconnect | #530 |

Contract: no confirmed TX without `tx.decision` `granted` + valid active TX lease;
session lease revoke on disconnect.

## Multi-channel + WebRTC on Pi

| Layer | Concern |
| --- | --- |
| Handset | N Opus decoders over WebRTC |
| Command Hub sidecar | WebRTC SFU/relay CPU on Pi; separate from PWA Listen pool |
| Site | Core TOT + 1s/250ms TX lease enforcement |

Bench ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)): p50/p95 latency, glitch rate,
CPU/RAM vs `(clients × channels)` before **production** media profile freeze.

## RF policy containment

Inherits [arc-threat-model.md](arc-threat-model.md):

- No dashboard token on client wire; OIDC/PKCE or local hub auth only.
- Hub optional **mTLS** to sites; handsets never hold Arc Noise site keys.
- Stale/offline channels deny new grants at hub before site sees intent.
- **Never migrate active TX grants** between hubs (v1 single hub session).

Implementation PR checklist: disconnect unkey, replay deny, expired TX lease,
core autonomy when hub down.

## Auth threat notes

- PKCE + short-lived tokens; secure enclave / Keychain storage on iOS.
- Local self-hosted auth must not weaken to long-lived dashboard cookies.
- `speaker_ref` in logs; redact callsign in default telemetry per [redaction.md](../contracts/redaction.md).

## QUIC (deferred)

`MediaTransport.QUIC_RESERVED` is documented for future eval only — not v1.