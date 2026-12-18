# ARC Command Client SDK (ARC-M03)

Shared Swift library for **handset ↔ ARC Command Hub** control (ADR [0017](../../../docs/adr/0017-arc-command-mobile-clients.md), [0018](../../../docs/adr/0018-arc-command-handset-hub-protocol.md), [arc-command-client.md](../../../docs/contracts/arc-command-client.md)). **Lab / mock-backed only** — no production media, live Hub, GPIO, or RF.

Parent: [epic #521](https://github.com/gmisner/moreopenrepeater/issues/521) · Stories: [#524](https://github.com/gmisner/moreopenrepeater/issues/524), receive audio [#529](https://github.com/gmisner/moreopenrepeater/issues/529), monitor/scan [#532](https://github.com/gmisner/moreopenrepeater/issues/532)

## Scope

| In this package | Out of scope (later issues) |
| --- | --- |
| Versioned JSON message models + codec | Live WebRTC stack (stub negotiator provided) |
| Session lifecycle, leases, freshness | Production Hub sidecar (#543) |
| `MockArcCommandHub` + signaling transport protocol | Dashboard token auth |
| Observable session state store (UI-agnostic) | SwiftUI app shell (#527+) |
| OIDC + PKCE, profiles, Keychain refresh, Bearer WSS | ASWebAuthenticationSession device path (draft; lab uses `LabOIDCAuthClient`) |
| `ReceiveAudioEngine` (listen-only), jitter, mute, fixture decoders | Live WebRTC ingress, Opus decode on device, Pi CPU/RAM gates |
| `Receive/BackgroundAudio/` — `AudioSessionController`, interruption/route/WSS resume policy (#533) | Physical lock/BT/call matrix; Push to Talk / TX modes (disabled) |
| `Monitor/` — scan modes, capability gates, overlap arbitration, resource limits (`presence.client` monitor IDs only) | Live multi-stream WebRTC on Pi ([#532](https://github.com/gmisner/moreopenrepeater/issues/532)) |

## Layout

- `Models/` — contract-aligned Codable types
- `Policy/` — protocol compatibility, media negotiation, freshness, TX screening
- `Lease/` — session and active-TX lease registries
- `Session/` — coordinator + state store (transport injected)
- `Directory/` — channel store, monitor vs TX selection, `directory.subscribe` coordinator (#531)
- `Transport/` — `ArcWebSocketSignalingTransport` (lab WSS / loopback WS), in-memory mock Hub, discovery / media protocols
- `Auth/` — OIDC + PKCE, network profiles, Keychain refresh, session credential vault
- `Support/` — bounded queues, replay guard, idempotency ledger
- `Receive/` — receive-only audio pipeline, mock transport/decoder/sink, iOS playback draft seam
- `Monitor/` — `ArcMonitorSession`, policy, `ArcMonitorController` (never mutates TX destination)
- `History/` — bounded RX/TX session metadata, dedupe + retention, `presence.sites` / `tx.request` / `tx.decision` ingest (#535)
- `Topology/` — directory + `presence.sites` + lab hub telemetry (peer links, published site coordinates); map annotations never infer operator GPS (#536)
- `Workspace/` — per–network-profile favorites + named monitor/layout snapshots (#534, #561); **no automatic TX restore**

## Workspaces persistence (#561)

| Store | Use |
| --- | --- |
| `InMemoryArcWorkspaceStore` | Swift tests, SwiftUI previews, lab shells without disk |
| `FileArcWorkspaceStore` | Durable on-device catalogs (OperatorShell default) |
| `ArcWorkspaceStoreFactory.makeFileStoreInApplicationSupport()` | Default file location |

**On disk:** `Application Support/ArcCommand/Workspaces/workspace_<network-profile-id>.json` (nonsensitive JSON only — no tokens, refresh material, or audio).

**Schema:** `schema_version` on `ArcWorkspaceProfileCatalog` / snapshots; legacy v1 catalogs (favorites-only) upgrade through `ArcWorkspaceMigration`. Future versions bump `ArcWorkspaceSchema.current`; readers reject catalogs below `minReadable`. `ArcWorkspacePolicy.migrate` normalizes loaded data before save.

**Restore context:** `ArcWorkspaceChannelContext.from(directory:)` uses the effective Hub-filtered directory (`directory.subscribe`) for visibility and `ptt_allowed` for workspace authorization. JWT `mor_arc.channels` is **not** used (ADR 0019 — future PTT bind only). Restore never applies or auto-selects a TX destination.

**Rollback:** delete `ArcCommand/Workspaces` under Application Support or switch apps back to `InMemoryArcWorkspaceStore`; no Hub/core impact.

## Monitor / scan capability gates (#532)

`hub.welcome` `capabilities` drive lab degradation (no new wire kinds):

| Capability | Behavior when absent |
| --- | --- |
| `multi.monitor` | Monitor taps refused (`monitor.not_capable`) |
| `multi.monitor.mix` | At most one concurrent audio monitor (`monitor.single_stream_only`); overlaps arbitrated to a single channel |
| `multi.monitor.stereo` | Stereo layout falls back to mixed or single |
| `multi.monitor.limit.N` | Refuse taps beyond `N` (`monitor.concurrent_limit`) |

Modes: single channel, traditional scan, priority scan (TX destination channel treated as priority tier in OperatorShell lab), and visual-only (UI activity without audio mix claim).

## Known gaps (draft v0.1)

- **WebRTC / Opus**: `MockMediaNegotiator` records offers; `ReceiveAudioEngine` replays diagnostic PCM fixtures via `FixtureOpusMediaDecoder`. No DTLS-SRTP on the wire in CI. Production adapters must bind ICE/SDP/media ingress to the authenticated WSS session (**no stub fallback** on real ingress).
- **Playback**: `MockAudioOutputSink` in tests; `AVAudioReceiveOutputSink` is an iOS draft seam only (no AVAudioEngine start in lab builds). Device audio smoke and Pi benchmarks remain gated ([#529](https://github.com/gmisner/moreopenrepeater/issues/529)).
- **HTTPS discovery**: `HTTPSDiscoveryClient` is a protocol; tests use in-memory documents.
- **OIDC**: `LabOIDCAuthClient` for mock Hub tests; `ASWebOIDCAuthClient` (iOS only) is a draft presentation seam; refresh tokens use `KeychainRefreshTokenStore`.

## Build & test

```bash
./scripts/check-arc-command-sdk.sh
./scripts/check-arc-command-sdk-wss.sh   # lab Hub socket smoke (#597)
./scripts/check-arc-history.sh
./scripts/check-arc-monitor-scan.sh
./scripts/check-arc-background-audio.sh
./scripts/check-arc-workspaces.sh
```

Requires Swift 6 / Xcode 16+ (iOS 18 SDK). Fixtures mirror `tests/contracts/fixtures/`.

macOS GitHub Actions layout (pins, retries, cancelled vs failed): [docs/arc-macos-ci.md](../../../docs/arc-macos-ci.md).

## Rollback

Remove or stop linking `ArcCommandSDK`; no impact on core repeater, FastAPI, or MOR PWA.