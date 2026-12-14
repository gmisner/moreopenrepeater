# ARC Command mobile — research inventory (#522)

Status: research companion to proposed ADR
[0017](../adr/0017-arc-command-mobile-clients.md). Parent epic
[#521](https://github.com/gmisner/moreopenrepeater/issues/521). Issue
[#522](https://github.com/gmisner/moreopenrepeater/issues/522).

This note is an **inventory only**; normative product choices stay in the
ADR (Proposed until maintainer approval).

## Issue and ADR map

| Track | Issue | ADR / doc | Status |
| --- | --- | --- | --- |
| Inter-site protocol (OIRP → Arc) | [#393](https://github.com/gmisner/moreopenrepeater/issues/393) | [0010](../adr/0010-arc-inter-repeater-protocol.md)–[0016](../adr/0016-openarc-oem-kit-legal.md), [arc.md](../contracts/arc.md) | Protocol ADRs **accepted**; module **disabled by default**, not production RF |
| Modular migration | [#221](https://github.com/gmisner/moreopenrepeater/issues/221) | (parent epic) | Core/autonomy invariants apply to any mobile TX path |
| Phone/iPad operator v1 (shipped surface) | [#486](https://github.com/gmisner/moreopenrepeater/issues/486) | [mobile-operator-client.md](mobile-operator-client.md) | **PWA chosen**; spike verified 2026-12-12 |
| ARC Command product (iPhone + iPad) | [#521](https://github.com/gmisner/moreopenrepeater/issues/521) | [0017](../adr/0017-arc-command-mobile-clients.md) | Discovery / ADR only in #522 |
| Client wire contracts (future) | [#523](https://github.com/gmisner/moreopenrepeater/issues/523) | TBD | Blocked on ADR approval |
| UI kit (future) | [#526](https://github.com/gmisner/moreopenrepeater/issues/526) | TBD | Blocked on ADR approval |

## Shipped operator-mobile surface (#486)

| Piece | Location | Notes |
| --- | --- | --- |
| PWA manifest + standalone | `frontend/public/manifest.webmanifest`, `frontend/index.html` | `display: standalone`, apple-touch meta |
| Mobile shell / tab bar | `frontend/src/layout/AppShell.tsx`, `PhoneTabBar.tsx`, `shell.css` | Dashboard · Activity · Listen · Links + More |
| Live listen (receive-only) | Listen routes + existing API audio stream | Max listeners, drop-behind behavior per `docs/docker.md` |
| Auth / roles | Existing dashboard login + API tokens | No phone-only PTT owner |
| Arc status (read) | `GET /api/arc`, dashboard `/arc` | Same PWA; not a native Arc peer |
| Hub multi-site view | Sites + per-site tokens | Poll remotes; not ARC Command dispatch yet |

Follow-on listen polish: #490–#496 (per #486).

## Arc contracts in tree (#393)

Summarized in [arc.md](../contracts/arc.md): `ARC1` media, CBOR signaling, Noise XX,
optional Opus, `ARCR` relay, conformance v0/v1 research harnesses, gateway lab
auto-bind (ADR 0013). **Arc authenticates site-to-site peers**, not handset
operator sessions — any mobile TX/RX contract is **out of band** until #523.

## Lease pattern precedent (#221)

Proposed core-mediated lease for shared link radio (design only):
[ADR 0007](../adr/0007-shared-radio-lease.md). Instructive for **expiring,
core-owned grants** on mobile PTT; not implemented and not normative for ARC
Command until a separate approved contract.

## Epic #521 capabilities (not built)

Directory/scan/PTT dispatch console, workspaces, background audio, Bluetooth,
topology map, Watch/accessory PTT — tracked as #523–#541. Mockups in the epic
are concept-only.