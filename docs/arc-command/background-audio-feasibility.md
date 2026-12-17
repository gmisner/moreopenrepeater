# ARC Command — background receive audio feasibility (#533)

Status: **RF-free feasibility spike** (2026-12-16). Parent epic
[#521](https://github.com/gmisner/moreopenrepeater/issues/521) · modular migration
[#221](https://github.com/gmisner/moreopenrepeater/issues/221). Product ADR
[0017](../adr/0017-arc-command-mobile-clients.md); protocol ADR
[0018](../adr/0018-arc-command-handset-hub-protocol.md); auth ADR
[0019](../adr/0019-arc-command-authentication-and-network-profiles.md).

**GearBox approval scope (this PR only):** signed physical iOS device, **receive-only**
monitor audio against **mock Hub** fixtures — **no transmit**, no PTT framework TX
path, no live Hub/WebRTC/production RF, no changes to core/PWA/repeater.

**Related:** TX fail-safe / suspend-unkey [#530](https://github.com/gmisner/moreopenrepeater/issues/530);
monitor multi-stream CPU [#532](https://github.com/gmisner/moreopenrepeater/issues/532);
receive pipeline [#529](https://github.com/gmisner/moreopenrepeater/issues/529).

## Problem statement

Operators need **continuous receive** while the iPhone is locked, accessory-routed
(Bluetooth headset, wired), or briefly interrupted (phone call, Siri). This spike
documents **what Apple allows for playback-only** monitor audio, which modes are
**unsupported and must stay disabled**, and how `AudioSessionController` + mock Hub
audio behave in CI versus on device.

## Stuck-TX risk (this spike)

| Risk | This PR |
| --- | --- |
| Stuck RF / stuck PTT while backgrounded | **Does not apply.** No mic capture, no `playAndRecord` TX path, no Push to Talk framework, no TX lease renewals, no Hub TX requests. |
| Accidental key after resume | **Does not apply** — receive engine only; `ReceiveAudioEngine` has no transmit APIs. |

When [#530](https://github.com/gmisner/moreopenrepeater/issues/530) lands, background
policy must be revalidated for **hold-to-talk**, active TX lease TTL (~1s), and
fail-safe unkey on suspend — **out of scope here**.

## Apple-supported receive path (adopted in lab)

Official references (verified December 2026):

| Mechanism | Use for ARC receive monitor | Source |
| --- | --- | --- |
| `AVAudioSession.Category.playback` | Primary category for listen-only repeater audio; continues with Ring/Silent switch and screen lock when background mode is set. | [playback category](https://developer.apple.com/documentation/avfaudio/avaudiosession/category-swift.struct/playback) |
| `AVAudioSession.Mode.default` | Default processing for playback (not VoIP `voiceChat`). | [AVAudioSession.Mode](https://developer.apple.com/documentation/avfaudio/avaudiosession/mode-swift.struct) |
| Bluetooth A2DP output | `.playback` routes to A2DP automatically; the lab adapter sets **no** category options. `allowBluetoothA2DP` is only for categories that support input (e.g. `playAndRecord`), so it is **not** used. HFP input is not used in this spike. Behavior must still be verified on a signed device (D5/D6). | [Category options](https://developer.apple.com/documentation/avfaudio/avaudiosession/categoryoptions) |
| `UIBackgroundModes` → `audio` | Required Info.plist capability so playback continues after app backgrounds / lock screen. | [UIBackgroundModes](https://developer.apple.com/documentation/bundleresources/information-property-list/uibackgroundmodes) |
| Interruption notifications | `AVAudioSession.interruptionNotification` — pause playout on `.began`, resume when `.ended` includes `.shouldResume`. | `AudioSessionNotificationBridge` in ClientSDK |
| Route change notifications | `AVAudioSession.routeChangeNotification` — reconnect policy when headset/BT connects or drops. | Same bridge as above. |
| Media services reset | `AVAudioSession.mediaServicesWereResetNotification` — re-activate session and resume receive policy. | Same bridge as above. |

### Interruptions, calls, Siri

- **Cellular/VoIP calls:** System sends audio session interruption **began**; receive playout should flush/pause (`ReceiveAudioEngine.handleInterruption`). Resume only when interruption **ended** and system sets **shouldResume** (user ended call or declined transient takeover).
- **Siri / voice assistant:** Typically interrupts non-mixable `playback` session; same handler path as calls.
- **Other apps (Music, Podcasts):** Non-mixable `playback` may be interrupted when another app starts non-mixable playback; optional future: `mixWithOthers` / ducking — **not enabled** in spike (avoid masking priority traffic).

### Lock screen / Now Playing

- Background execution for monitor audio does **not** require Push to Talk; it requires **active playback** + `audio` background mode.
- **Now Playing** (`MPNowPlayingInfoCenter` / remote command center) is optional for operator UX (channel label, mute). Spike does not require Now Playing for feasibility; adding it improves CarPlay/Lock screen discoverability ([#533](https://github.com/gmisner/moreopenrepeater/issues/533) follow-on).
- Apple guidance: [Becoming a now playable app](https://developer.apple.com/documentation/mediaplayer/becoming-a-now-playable-app) (iOS 17+).

### Bluetooth / headset routes

- **Wired headphones:** Route change reason `newDeviceAvailable` / `oldDeviceUnavailable`.
- **Bluetooth A2DP:** `playback` routes to A2DP output automatically; no explicit category option is set (`allowBluetoothA2DP` applies to input-capable categories). Verify on device (D5/D6).
- **Bluetooth HFP (hands-free mic):** Used with `playAndRecord` + `allowBluetoothHFP` — **disabled** in spike (no mic).

## Entitlements and capabilities

| Capability / entitlement | Needed for receive-only spike? | Notes |
| --- | --- | --- |
| Background Modes → **Audio** | **Yes** | Xcode capability → `UIBackgroundModes` includes `audio`. |
| Push to Talk: `com.apple.developer.push-to-talk` | **No (disabled)** | Boolean entitlement; required for [Push to Talk](https://developer.apple.com/documentation/pushtotalk) / `PTChannelManager`. ARC Command must **document and not adopt** until product approves walkie-talkie UX. |
| `UIBackgroundModes` → `push-to-talk` | **No (disabled)** | Listed in Apple’s background modes enum; tied to Push to Talk framework — not used here. |
| `UIBackgroundModes` → `voip` | **No (disabled)** | For CallKit VoIP; not ARC Command Hub WebRTC monitor. |
| Microphone usage description | **No** | Receive-only; no `NSMicrophoneUsageDescription` for this spike. |

## Unsupported modes (must stay DISABLED)

Enforced in code via `ArcReceiveBackgroundAudioModePolicy` + `AudioSessionController.requestMode`:

| Mode | Why disabled |
| --- | --- |
| `pushToTalkFramework` | Separate entitlement + system PTT UI; TX semantics. |
| `playAndRecordTransmit` | Mic + hold-to-talk; gated on [#530](https://github.com/gmisner/moreopenrepeater/issues/530). |
| `voipCallKit` | Cellular-style VoIP background; wrong product shape. |
| `ambientMixOnly` | Does not sustain locked-screen monitor receive. |

## Battery and network implications

| Factor | Receive-only spike expectation |
| --- | --- |
| CPU | Opus decode + jitter (`ReceiveAudioEngine`) — mock PCM in CI; device uses fixtures until WebRTC gate [#529](https://github.com/gmisner/moreopenrepeater/issues/529). Multi-monitor increases decode count [#532](https://github.com/gmisner/moreopenrepeater/issues/532). |
| Radio | Background `audio` keeps app alive while **playing**; WSS/WebRTC still need foreground networking budget when app is fully suspended without active audio — policy: keep **playback active** during monitor, reconnect signaling on drop (`notifyWSSDisconnected` / `notifyWSSReconnected`). |
| Battery | Continuous receive is higher than scan-only UI; Operator should document measured drain in device matrix. |

## Lab implementation (this PR)

| Component | Role |
| --- | --- |
| `AudioSessionController` | Interruption, route change, WSS reconnect resume policy; rejects unsupported modes. |
| `FakeAudioSessionActivating` / `FakeAudioSessionEventSource` | CI unit tests without hardware. |
| `AudioSessionNotificationBridge` + `AVAudioSessionReceivePlaybackActivator` | iOS device adapters (signed app target, not exercised in CI). |
| `OperatorBackgroundReceiveLab` | OperatorShell wiring to mock transport + receive engine. |
| `scripts/check-arc-background-audio.sh` | Filtered Swift tests in CI. |

Mock Hub audio: `MockMediaReceiveTransport` + `ReceiveAudioEngine` with lab
`ReceiveMediaSessionBinding` (non-empty `wssSessionBinding`); no production WSS.

## Physical device test matrix (GearBox)

Expected results are **hypotheses** from Apple docs + lab policy. **PASS/FAIL** columns
are for hardware only.

| # | Scenario | Steps (summary) | Expected (hypothesis) | PASS/FAIL | Notes |
| --- | --- | --- | --- | --- | --- |
| D1 | Lock screen receive | Start mock receive; lock device 2+ min | Audio continues or resumes per policy | | |
| D2 | Silent switch | Toggle Ring/Silent during receive | `playback` continues per Apple docs | | |
| D3 | Wired headset attach | Plug headphones during receive | Route change; playout resumes | | |
| D4 | Wired detach | Unplug during receive | Pause/resume; no crash | | |
| D5 | Bluetooth connect | Pair/connect A2DP during receive | Output moves to BT; audio audible | | |
| D6 | Bluetooth drop | Walk out of range | Route change; reconnect policy | | |
| D7 | Incoming phone call | GSM call during receive | Interruption began; no TX | | |
| D8 | Call end | End call | Resume if `shouldResume` | | |
| D9 | Siri invoke | Hold side button / Hey Siri | Interrupt then resume | | |
| D10 | WSS drop (lab) | Kill mock feed / airplane mode toggle | `waitingForWSSReconnect` then resume | | |
| D11 | Unsupported mode guard | Attempt PTT mode in debugger | `modeDisabled` / explicit disabled state | | SIMULATED in CI |

**CI (SIMULATED):** rows covered by `BackgroundAudioSessionTests` — mode rejection,
interruption resume, route change, WSS policy.

**PHYSICAL (pending GearBox):** D1–D10 on signed iOS 18+ device.

Detailed runbook: [background-audio-device-runbook.md](./background-audio-device-runbook.md).

## Rollback

Remove Background Modes → Audio from app target; stop using `AudioSessionController`.
No Hub, core, or PWA changes in this spike.

## Open questions for GearBox / Architect

1. Is **Now Playing** metadata required for MVP lock-screen operator UX?
2. Should monitor use **`mixWithOthers`** when another app plays short prompts?
3. Multi-channel monitor: one mixed `AVAudioEngine` bus vs per-channel graphs ([#532](https://github.com/gmisner/moreopenrepeater/issues/532))?
4. After [#530](https://github.com/gmisner/moreopenrepeater/issues/530), is Push to Talk framework ever desired vs custom PTT UI?