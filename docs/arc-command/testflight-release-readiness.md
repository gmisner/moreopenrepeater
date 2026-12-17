# ARC Command lab apps — TestFlight and release readiness (#541)

Status: **documentation / checklist only** (2026-12-17). Parent epic
[#521](https://github.com/gmisner/moreopenrepeater/issues/521); modular migration
[#221](https://github.com/gmisner/moreopenrepeater/issues/221). Product ADR
[0017](../adr/0017-arc-command-mobile-clients.md).

**GearBox approval (M20 scope):** prepare signed lab distribution **documentation**,
entitlement and privacy **expectations**, versioning policy, and smoke matrices.
**Do not** submit to App Store Connect from automation in this issue.
**No** live RF, production Hub media, `src/`/`core/` changes, or repeater/PWA behavior
changes.

**Related issues:** [#393](https://github.com/gmisner/moreopenrepeater/issues/393) (Arc
inter-site, disabled by default), [#486](https://github.com/gmisner/moreopenrepeater/issues/486)
(PWA operator client — must remain valid).

## What ships vs what is library-only

| Surface | Path | TestFlight binary? | Role |
| --- | --- | --- | --- |
| **LabHost** | `apps/ArcCommand/LabHost/` | **Yes** — only Xcode app target | Universal iPhone/iPad host; **LAB · MOCK HUB** banner; embeds packages below |
| **OperatorShell** | `apps/ArcCommand/OperatorShell/` | No (SwiftPM) | iPhone operator dashboard UI in LabHost |
| **iPadDispatch** | `apps/ArcCommand/iPadDispatch/` | No (SwiftPM) | iPad dispatch console UI in LabHost |
| **ClientSDK** | `apps/ArcCommand/ClientSDK/` | No | Session, directory, receive audio lab APIs |
| **DesignSystem** | `apps/ArcCommand/DesignSystem/` | No | Shared SwiftUI chrome |

Future **production** ARC Command (separate app ID / target) is out of M20; this doc
describes **lab** TestFlight readiness for internal and GearBox validation.

## Maintainer and safety gates (must pass before external TestFlight)

| Gate | Requirement | Evidence |
| --- | --- | --- |
| **No live RF** | LabHost must not key hardware, GPIO, or site TX paths | Mock Hub only; PTT grants simulated in-process |
| **No production Hub** | No WSS/WebRTC to operator Command Hub in lab SKU | `LabHostMockHub` + bundle fixture JSON |
| **GearBox sign-off** | Explicit approval for each capability that leaves “mock only” | Issue comment + updated matrix row |
| **Maintainer release gate** (#541 AC) | Documented device/hardware evidence, safe unkey validation, no open critical defects | Linked TestFlight build + completed checklists below |
| **PWA / repeater regression** | Dashboard PWA and autonomous repeater unchanged | Pi + phone soak per [0017 test strategy](../adr/0017-arc-command-mobile-clients.md#test-strategy) |
| **Background audio** | `UIBackgroundModes` → `audio` only when receive spike is enabled on the **app target** | [background-audio-feasibility.md](./background-audio-feasibility.md); lab host **does not** enable this by default |
| **Push to Talk / VoIP** | Stay **disabled** until separate approval | No `com.apple.developer.push-to-talk`, no `voip` background mode |
| **TX / mic** | No `NSMicrophoneUsageDescription` for mock-only lab | Gated on [#530](https://github.com/gmisner/moreopenrepeater/issues/530) + RF policy |
| **Auth to real Hub** | OIDC/JWT LAN/VPN smoke | [#525](https://github.com/gmisner/moreopenrepeater/issues/525) follow-on; not lab TestFlight v0 |

## Apple Developer prerequisites

1. **Paid** Apple Developer Program membership (TestFlight requires it; free personal teams
   are limited to ~7-day provisioning and are unsuitable for sustained beta).
2. **App ID** registered for the lab bundle identifier (see signing).
3. **Certificates:** Apple Development + Apple Distribution (Xcode managed signing is OK).
4. **App Store Connect** app record for the lab bundle ID (internal testing group for
   maintainers and GearBox first; external testing only after privacy review and gates above).

## Signing

### Local overrides (device + archive)

1. Copy
   [`apps/ArcCommand/LabHost/Config/Local.xcconfig.example`](../../apps/ArcCommand/LabHost/Config/Local.xcconfig.example)
   → `Config/Local.xcconfig` (git-ignored).
2. Set `DEVELOPMENT_TEAM` to the MOR/org team ID.
3. Set `PRODUCT_BUNDLE_IDENTIFIER` to the **registered** App ID (do not ship TestFlight
   with the default `com.example.arccommand.lab` from
   [`Base.xcconfig`](../../apps/ArcCommand/LabHost/Config/Base.xcconfig)).

### Xcode target settings (already in project)

- **Code sign style:** Automatic (`ArcCommandLabHost` target).
- **Platforms:** `iphoneos` + `iphonesimulator`; **iOS 18.0** minimum (`IPHONEOS_DEPLOYMENT_TARGET`).
- **Device families:** iPhone + iPad (`TARGETED_DEVICE_FAMILY = 1,2`).

### CI (unsigned)

```bash
./scripts/check-arc-lab-host.sh
```

Uses `CODE_SIGNING_ALLOWED=NO` and a simulator destination — parity for compile/link only.
See [arc-macos-ci.md](../arc-macos-ci.md).

## Entitlements and capabilities

### LabHost as committed (mock-only SKU)

| Item | LabHost today | When enabling feature |
| --- | --- | --- |
| Background Modes → **Audio** | **Off** (no `UIBackgroundModes` in generated Info.plist) | Enable on app target + signed device matrix [#533](./background-audio-feasibility.md) |
| **Push to Talk** entitlement | **Off** | Product + Architect approval; not for lab v0 |
| `UIBackgroundModes` → `voip` | **Off** | Never for Hub WebRTC monitor path |
| `UIBackgroundModes` → `push-to-talk` | **Off** | Tied to Apple PTT framework |
| **Associated domains / App Groups** | **Off** | Future Hub auth/deep links [#525] |
| **Keychain Sharing** | **Off** | Future credential storage — document access groups in a separate PR |
| **Watch** companion | **Off** in LabHost | Watch app target + pairing [#539](./apple-watch-companion-feasibility.md) |

Normative receive-only audio policy and disabled modes are enforced in ClientSDK
(`ArcReceiveBackgroundAudioModePolicy`, `AudioSessionController`) — see
[background-audio-feasibility.md](./background-audio-feasibility.md#entitlements-and-capabilities).

### Xcode steps (when Background Audio is approved for a build)

1. Select target **ArcCommandLabHost** → **Signing & Capabilities** → **+ Capability** →
   **Background Modes** → check **Audio**.
2. Confirm generated Info.plist contains `UIBackgroundModes` = `audio` only (not `voip` or
   `push-to-talk`).
3. Wire lab UI to `OperatorBackgroundReceiveLab` (OperatorShell) on device; run D1–D10
   matrix in the device runbook.

## Privacy strings and App Store disclosures

### Lab mock SKU (current code paths)

LabHost loads a **bundle fixture** and **in-memory Mock Hub**. It does not open microphone,
camera, location, contacts, or outbound network sockets for Hub/media.

| `Info.plist` key | Required for mock lab? | Notes |
| --- | --- | --- |
| `NSMicrophoneUsageDescription` | **No** | Add before any real TX / `playAndRecord` path ([#530]) |
| `NSLocalNetworkUsageDescription` | **No** until LAN Hub | Required when connecting to operator LAN Command Hub or discovery |
| `NSBonjourServices` | **No** until discovery | Pair with local network string if Bonjour used |
| `NSCameraUsageDescription` | **No** | Not in ARC Command v1 scope |
| `NSBluetoothAlwaysUsageDescription` | **No** for mock | Physical BT route tests use system audio routing; document if always-on BT APIs added |

### App Privacy (nutrition labels)

For **internal** TestFlight, still declare accurately in App Store Connect:

- **Data collected:** none for mock-only builds (no analytics SDK in tree).
- **Data linked to user:** none for mock-only builds.
- If later builds add Hub auth, update labels for **authentication tokens** (not content of
  transmissions — ADR 0017 redaction posture).

## Versioning

Source of truth: [`apps/ArcCommand/LabHost/Config/Base.xcconfig`](../../apps/ArcCommand/LabHost/Config/Base.xcconfig).

| Field | Purpose | Lab policy |
| --- | --- | --- |
| `MARKETING_VERSION` | User-visible **Version** (CFBundleShortVersionString) | SemVer pre-1.0 (e.g. `0.1.0`); bump minor for TestFlight milestones |
| `CURRENT_PROJECT_VERSION` | **Build** (CFBundleVersion) | **Monotonic integer** per uploaded IPA; increment every App Store Connect upload |

Align release notes in TestFlight with git tag or PR SHA for traceability.

## Xcode scheme notes

| Setting | Value |
| --- | --- |
| Scheme | **ArcCommandLabHost** (shared under `xcshareddata/xcschemes/`) |
| Run / Test | **Debug** |
| Profile / **Archive** | **Release** |
| Archive entry | Enabled (`buildForArchiving = YES`) |
| Swift packages | Local references to `ClientSDK`, `DesignSystem`, `OperatorShell`, `iPadDispatch` — resolve packages once after clone (`File → Packages → Resolve Package Versions`) |

**OperatorShell** and **iPadDispatch** do not have separate app schemes; validate via:

```bash
./scripts/check-arc-operator-shell.sh
./scripts/check-arc-ipad-dispatch.sh
```

SwiftUI previews: open `OperatorShell/Package.swift` or `iPadDispatch/Package.swift` in Xcode.

## Archive and TestFlight upload (maintainer manual)

1. Open `apps/ArcCommand/LabHost/ArcCommandLabHost.xcodeproj`.
2. Select scheme **ArcCommandLabHost**, destination **Any iOS Device (arm64)**.
3. **Product → Archive** (Release).
4. **Distribute App** → **App Store Connect** → upload (not “development ad hoc” for TestFlight).
5. In App Store Connect: wait for processing; add build to **Internal Testing** group.
6. Document build number, SHA, and checklist completion in #541.

**Out of scope for agents:** clicking Submit for Review, pricing, or production release.

## Smoke and regression matrix

Distinguish **SIMULATED** (CI/scripts), **SIMULATOR** (manual Xcode), and **PHYSICAL**
(signed device). Mark PASS/FAIL in #541 when executing.

### A — Automated (SIMULATED)

| ID | Command / workflow | Covers |
| --- | --- | --- |
| A1 | `SWIFT_TEST_TIMEOUT=600 ./scripts/ci/run-arc-macos-swift-checks.sh` | Full Arc Swift stack including LabHost xcodebuild |
| A2 | `arc-macos-swift` workflow on PR | Same as A1 on `macos-15` |

### B — LabHost UI (SIMULATOR)

| ID | Steps | Expected |
| --- | --- | --- |
| B1 | iPhone sim → Run LabHost | Operator dashboard; top **LAB · MOCK HUB** banner |
| B2 | iPad sim → Run LabHost | Dispatch split view + TX panel; same banner |
| B3 | PTT (mock) | Grant chrome only after simulated hub decision; no crash |
| B4 | Rotate / size classes | iPad layout adapts per `ArcDispatchLayoutConfiguration` |

### C — Signed device (PHYSICAL, lab SKU)

| ID | Steps | Expected |
| --- | --- | --- |
| C1 | Install via Xcode with `Local.xcconfig` | App launches; Developer Mode trusted |
| C2 | Cold start | Welcome fixture loads; session connects to mock hub |
| C3 | Background/lock | **No** background audio claim in default SKU — app suspends normally |
| C4 | VoiceOver spot-check | TX destination and monitor state announced (OperatorShell / iPadDispatch) |

### D — Background receive (PHYSICAL, optional capability build only)

Use rows D1–D10 from [background-audio-feasibility.md](./background-audio-feasibility.md#physical-device-test-matrix-gearbox)
when Background Modes → Audio is enabled on the target.

### E — PWA and repeater regression (PHYSICAL + Pi)

| ID | Steps | Expected |
| --- | --- | --- |
| E1 | PWA install + login on same phone | [#486](../research/mobile-operator-client.md) flows work |
| E2 | Listen / dashboard | No regression when ARC lab app installed alongside PWA |
| E3 | Repeater soak | Local repeat, IDs, timeout — **no** dependency on LabHost or FastAPI in real-time path |

### F — Explicitly deferred (do not mark PASS without gates)

| ID | Scenario | Blocker |
| --- | --- | --- |
| F1 | Weak-network Hub session | Real Command Hub + [#525] auth |
| F2 | WebRTC receive media | [#529] production media profile |
| F3 | RF bench / GPIO PTT | Maintainer + GearBox RF approval |
| F4 | LAN / private CA OIDC | [#525] TestFlight LAN spike |
| F5 | Apple Watch lab | Separate Watch target + [#539] device runbook |

## Rollback

- Stop distributing TestFlight build; remove internal testers if needed.
- Delete lab app from devices; **no** Pi, `core/`, or PWA deployment impact.
- Revert capability changes (Background Audio, etc.) on the Xcode target; rebuild unsigned CI.

## References

- Lab host install: [`apps/ArcCommand/LabHost/README.md`](../../apps/ArcCommand/LabHost/README.md)
- Background audio: [feasibility](./background-audio-feasibility.md), [device runbook](./background-audio-device-runbook.md)
- Watch companion: [feasibility](./apple-watch-companion-feasibility.md), [device runbook](./apple-watch-companion-device-runbook.md)
- PTT simulation contract: [ptt-arbitration-contract.md](./ptt-arbitration-contract.md)
- CI: [arc-macos-ci.md](../arc-macos-ci.md)