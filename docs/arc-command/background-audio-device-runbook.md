# ARC Command — background receive audio device runbook (#533)

**Audience:** GearBox (product owner) on a **signed physical iPhone** (iOS 18+).
**Scope:** Receive-only mock Hub audio — **no TX, no PTT, no live RF, no production Hub.**

Status key:

| Tag | Meaning |
| --- | --- |
| **SIMULATED** | Automated in CI (`./scripts/check-arc-background-audio.sh` on macOS). |
| **PHYSICAL** | Requires device steps below; agent did **not** run these. |

## Prerequisites

- Apple Developer account; app ID with **Background Modes → Audio** enabled.
- **Do not** enable Push to Talk entitlement or `UIBackgroundModes` `push-to-talk` for this spike.
- Xcode 16+; clone branch `feat/arc-m12-background-audio-spike`.
- Network profile / OIDC secrets: configure locally — **never commit** credentials.

## Signing and capabilities

1. Open the ARC Command iOS app target (or temporary lab host that links `ArcCommandOperatorShell` + ClientSDK).
2. **Signing & Capabilities** → add **Background Modes** → check **Audio, AirPlay, and Picture in Picture** (audio portion only required for spike).
3. Confirm Info.plist contains `UIBackgroundModes` array with `audio` ([Apple documentation](https://developer.apple.com/documentation/bundleresources/information-property-list/uibackgroundmodes)).
4. Verify **no** `com.apple.developer.push-to-talk` entitlement and no microphone usage string unless a future TX spike adds them.

## Build and run

```bash
cd apps/ArcCommand/ClientSDK
swift test --filter BackgroundAudio    # SIMULATED — run on Mac first

# Device app build: use your Xcode project / scheme that embeds OperatorShell lab UI.
# Wire on launch:
#   let lab = OperatorBackgroundReceiveLab.makeReceiveOnlySession(
#       eventSource: AudioSessionNotificationBridge()
#   )
#   try await lab.audioSession.beginReceivePlayback(background: false)
#   try await lab.receiveEngine.start(binding: <lab binding with mock wss id>)
```

For mock audio source:

1. Use `MockMediaReceiveTransport` and enqueue `EncodedMediaFrame` fixtures (same pattern as `ReceiveAudioEngineTests`).
2. Optionally connect `OperatorLabEnvironment.makeConnectedSession` for dashboard context — **media remains mock**, not live WebRTC.

On device, swap `FakeAudioSessionActivating` for `AVAudioSessionReceivePlaybackActivator` and attach `AudioSessionNotificationBridge` as `eventSource`.

## Recording results

1. Copy the matrix from [background-audio-feasibility.md](./background-audio-feasibility.md#physical-device-test-matrix-gearbox).
2. For each **PHYSICAL** row D1–D10, record **PASS/FAIL**, iOS version, device model, audio route, and notes (dropouts, delay, resume failures).
3. Capture `AudioSessionController.telemetry` counters if exposed in lab UI (interruptions, route changes, WSS disconnects).
4. File issues for any FAIL with logs (no audio content in attachments per redaction policy).

## SIMULATED checklist (CI / local Mac)

```bash
./scripts/check-arc-background-audio.sh
./scripts/check-arc-command-sdk.sh
./scripts/check-arc-history.sh
./scripts/check-arc-workspaces.sh
./scripts/check-arc-topology.sh
./scripts/check-arc-diagnostics.sh
./scripts/check-arc-monitor-scan.sh
./scripts/check-arc-operator-shell.sh
```

Expected: all exit 0. **SIMULATED** coverage includes unsupported mode rejection and resume policy — not lock screen or Bluetooth hardware.

## When #530 lands

Re-run device matrix with **hold-to-talk disabled by default** until Architect approves TX background policy. Confirm unkey on suspend and no TX resume after WSS reconnect before enabling `playAndRecordTransmit` mode in code.