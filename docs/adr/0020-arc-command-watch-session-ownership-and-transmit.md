# ADR 0020 — ARC Command Watch session ownership and transmit

**Accepted** · 2026-12-17 · [#576](https://github.com/gmisner/moreopenrepeater/issues/576)

GearBox accepted the design and approved the RF-free feasibility spikes for
[independent Watch access (#579)](https://github.com/gmisner/moreopenrepeater/issues/579)
and [Watch PTT with mock grants (#580)](https://github.com/gmisner/moreopenrepeater/issues/580).
Watch TX integration and live RF retain the separate gates below.

Related [ADR 0017](0017-arc-command-mobile-clients.md),
[ADR 0018](0018-arc-command-handset-hub-protocol.md),
[ADR 0019](0019-arc-command-authentication-and-network-profiles.md),
[#539](https://github.com/gmisner/moreopenrepeater/issues/539), and
[#221](https://github.com/gmisner/moreopenrepeater/issues/221).

## Context

GearBox approved a paired Watch companion and identified phone-independent
operation and Watch PTT as v1 product goals, subject to feasibility. A cellular
Watch can stay paired when the iPhone is unavailable. Cellular access still
requires a reachable Hub and IdP, and watchOS restricts low-level TCP/UDP and
WebSocket use to specific circumstances such as active audio streaming. The
platform's Push to Talk channel manager is available on iOS, iPadOS, and Mac
Catalyst. Direct HTTPS and web-based sign-in are supported on watchOS.
See [Apple TN3135](https://developer.apple.com/documentation/technotes/tn3135-low-level-networking-on-watchos),
[PTChannelManager availability](https://developer.apple.com/documentation/pushtotalk/ptchannelmanager.md), and
[independent watchOS apps](https://developer.apple.com/documentation/watchos-apps/creating-independent-watchos-apps).

The [#539 feasibility ruling](https://github.com/gmisner/moreopenrepeater/issues/539#issuecomment-7821282955)
authorizes a paired, read-only mock spike. The handset arbitration work in
[#530](https://github.com/gmisner/moreopenrepeater/issues/530) established lab
behavior, a [bench plan](../arc-command/ptt-arbitration-contract.md), and an
[isolated RF-free bench plan](../arc-command/ptt-isolated-bench-plan.md). Physical
unkey and production media evidence remain separate gates.

## Decision

### Paired companion

The iPhone owns the Hub session and sends a bounded, redacted projection over
WatchConnectivity. The Watch displays channel and connection context, a short
tail of transmission metadata, and user-configurable haptics and complication
content. Show the last context with its age. Use **iPhone disconnected** when
disconnect is known and a stale-sync indicator when updates simply stop. Expire
live indicators locally. Clear sensitive content on expiry or when logout,
profile switch, or authorization loss is observed. Store no Hub credentials or
grant material in the projection. The #539 mock spike exercises snapshot sync
and presentation with no microphone, media transport, or transmit controls.

### Phone-independent access

Evaluate foreground, read-only HTTPS to an operator-configured Hub first. The
Watch would be a separate public OIDC client under ADR 0019's authorization
code and PKCE `S256` model. Validate the issuer, callback, credential storage,
Hub audience, and revocation on a signed device. Provision a read-only Watch
session with server-enforced site and channel permissions. The Watch obtains
its own credentials and session. Phone credentials and app session state stay
on the phone. Test the selected Hub and IdP route over Watch Wi-Fi and cellular
with the phone unavailable. Keep self-hosting viable without a required MOR
cloud service. Treat HTTPS request/response for read data as a new client
profile that needs a contract review before implementation.

The iPhone may remain signed in while a Watch read session is active. Keep
their session IDs, credentials, subscription state, and revocation independent.
If transmit is approved later, authenticate each device's intent and bind it
to its own current Hub session. The core arbitrates competing requests under
existing site policy. A second client cannot take over an active grant by
reusing the same operator identity. When an operator switches devices, release
the old grant or wait for its bounded expiry before transmitting from the new
device. Require a fresh press for the explicit destination after a switch or
reconnect.

### Transmit candidate and invariants

Keep Watch PTT as a v1 goal. Evaluate a foreground-only Watch transmit path
first, using an Apple-supported audio and network mode demonstrated on the
target device. Persistent WSS/WebRTC and background or wrist-down TX require
their own evidence. WatchConnectivity delivery, delayed messages, and
notifications cannot authorize a press, renew a grant, or serve as the release
path.

- The core exclusively owns grants, arbitration, PTT, time-out timer, and ID.
  Local repeating and fail-safe unkey run independently of the Watch, iPhone,
  Hub, and telemetry.
- Bind every press, grant, media stream, renewal, and release to the current
  authenticated session, destination, and applicable grant. Only a current
  core grant permits TX. Surface granted state without implying RF confirmation.
- A released, revoked, or expired grant is terminal. Stop hold intent and
  renewals on interruption or lost eligibility. The core revokes or expires the
  grant even when release delivery fails. Drop old media and queued intent.
  Reconnect, route recovery, and device switching require a new grant.
- Retain ADR 0018's lab **1 s TTL** from acceptance and **250 ms sender
  renewal cadence**. Production timing requires measured evidence. Keep
  the Watch unavailable for TX whenever the OS or network cannot meet the
  approved conditions.

## Approval and evidence

| Stage | Required scope and evidence |
| --- | --- |
| Paired companion | The approved #539 mock spike can proceed independently. Exercise snapshot expiry, delayed delivery, and logout/profile-switch clearing. |
| Independent access feasibility | Separate GearBox approval for a signed-device, RF-free spike. Verify Watch sign-in, credential isolation, scope and revocation, and fresh read data over Wi-Fi and cellular with the iPhone unavailable. Document supported device and network configurations. |
| Watch PTT feasibility | Separate GearBox approval for a signed-device mock-grant spike. Verify a supported foreground audio/network path and measure grant, renewal, and release behavior under weak links, wrist-down or suspension, audio interruption, process death, and reconnect. Test contention with the handset signed in and verify that late intents are discarded. Keep unsupported modes disabled. |
| Watch TX integration | Accept this ADR, validate the handset/core PTT path, and approve any hardware-impacting changes and isolated bench work separately. Measure worst-case time to RF unkey with independent carrier evidence alongside grant/renewal/release events, while preserving local repeat, ID, and time-out behavior. Live RF requires its own approval. |

## Alternatives considered

- **Paired mirror as the sole Watch profile.** Suitable for the first spike.
  It depends on phone availability for timely updates and cannot satisfy the
  phone-independent goal.
- **Watch as a general ARC Command WSS/WebRTC client.** Defer pending evidence
  that a supported operating mode covers idle, active, and interrupted PTT
  states on hardware.
- **Watch button relayed to the phone over WatchConnectivity.** Reject for TX.
  Opportunistic message delivery and phone reachability cannot establish a
  continuous, current hold or a reliable release.

The paired companion can ship independently of the later profiles. If platform
or safety evidence fails, keep Watch TX disabled and retain the validated read
features. Changes to Hub contracts, core integration, and deployment each belong
in their own reviewable PRs.

## Lab spikes (cross-links)

| Stage | Tracking | Artifacts |
| --- | --- | --- |
| Paired read-only companion | [#539](https://github.com/gmisner/moreopenrepeater/issues/539) | `apps/ArcCommand/WatchCompanion/`, [apple-watch-companion-feasibility.md](../arc-command/apple-watch-companion-feasibility.md) |
| Phone-independent read (HTTPS + Watch OIDC) | [#579](https://github.com/gmisner/moreopenrepeater/issues/579) | `apps/ArcCommand/WatchIndependentRead/`, [apple-watch-independent-read-spike.md](../arc-command/apple-watch-independent-read-spike.md), [device matrix](../arc-command/apple-watch-independent-read-device-matrix.md), [HTTPS lab contract](../contracts/arc-command-watch-read-https-lab.md) |
