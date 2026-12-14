# ARC Command Client SDK (ARC-M03)

Shared Swift library for **handset ↔ ARC Command Hub** control (ADR [0017](../../../docs/adr/0017-arc-command-mobile-clients.md), [0018](../../../docs/adr/0018-arc-command-handset-hub-protocol.md), [arc-command-client.md](../../../docs/contracts/arc-command-client.md)). **Lab / mock-backed only** — no production media, live Hub, GPIO, or RF.

Parent: [epic #521](https://github.com/gmisner/moreopenrepeater/issues/521) · Stories: [#524](https://github.com/gmisner/moreopenrepeater/issues/524), receive audio [#529](https://github.com/gmisner/moreopenrepeater/issues/529)

## Scope

| In this package | Out of scope (later issues) |
| --- | --- |
| Versioned JSON message models + codec | Live WebRTC stack (stub negotiator provided) |
| Session lifecycle, leases, freshness | Production Hub sidecar (#543) |
| `MockArcCommandHub` + signaling transport protocol | Dashboard token auth |
| Observable session state store (UI-agnostic) | SwiftUI app shell (#527+) |
| OIDC + PKCE, profiles, Keychain refresh, Bearer WSS | ASWebAuthenticationSession device path (draft; lab uses `LabOIDCAuthClient`) |
| `ReceiveAudioEngine` (listen-only), jitter, mute, fixture decoders | Live WebRTC ingress, Opus decode on device, Pi CPU/RAM gates |

## Layout

- `Models/` — contract-aligned Codable types
- `Policy/` — protocol compatibility, media negotiation, freshness, TX screening
- `Lease/` — session and active-TX lease registries
- `Session/` — coordinator + state store (transport injected)
- `Directory/` — channel store, monitor vs TX selection, `directory.subscribe` coordinator (#531)
- `Transport/` — signaling / discovery / media protocols + mock Hub
- `Auth/` — OIDC + PKCE, network profiles, Keychain refresh, session credential vault
- `Support/` — bounded queues, replay guard, idempotency ledger
- `Receive/` — receive-only audio pipeline, mock transport/decoder/sink, iOS playback draft seam

## Known gaps (draft v0.1)

- **WebRTC / Opus**: `MockMediaNegotiator` records offers; `ReceiveAudioEngine` replays diagnostic PCM fixtures via `FixtureOpusMediaDecoder`. No DTLS-SRTP on the wire in CI. Production adapters must bind ICE/SDP/media ingress to the authenticated WSS session (**no stub fallback** on real ingress).
- **Playback**: `MockAudioOutputSink` in tests; `AVAudioReceiveOutputSink` is an iOS draft seam only (no AVAudioEngine start in lab builds). Device audio smoke and Pi benchmarks remain gated ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)).
- **HTTPS discovery**: `HTTPSDiscoveryClient` is a protocol; tests use in-memory documents.
- **OIDC**: `LabOIDCAuthClient` for mock Hub tests; `ASWebOIDCAuthClient` (iOS only) is a draft presentation seam; refresh tokens use `KeychainRefreshTokenStore`.

## Build & test

```bash
./scripts/check-arc-command-sdk.sh
```

Requires Swift 6 / Xcode 16+ (iOS 18 SDK). Fixtures mirror `tests/contracts/fixtures/`.

## Rollback

Remove or stop linking `ArcCommandSDK`; no impact on core repeater, FastAPI, or MOR PWA.