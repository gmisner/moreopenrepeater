# Arc contracts (site-to-site)

Status: draft. ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) (accepted),
operations [ADR 0011](../adr/0011-arc-operations-and-placement.md) (accepted),
issue #393.
Implemented as plain data in `contracts.arc`. The API has a **disabled-by-default**
scaffold (`api.arc_module`, config facet `arc`); it does not import the wire
contracts for peer sessions yet, and core / audio / PTT are unchanged.

Research wire sketch: [custom-repeater-protocol.md](../research/custom-repeater-protocol.md) §2b.

## What is defined

| Piece | Where | Notes |
| --- | --- | --- |
| Binary common + media framing | `ArcMediaPacket`, `parse_media_packet` | `ARC1` eye, 32-byte header before payload |
| Signaling messages | `SessionHello` / `Accept` / `Reject`, `Link*`, `Talkgroup*`, `PresenceAnnounce`, `TelemetryReport` | Discriminated on `method` |
| JSON Schema | [schema/arc_signal.v1.json](schema/arc_signal.v1.json) | Generated; debug/fixture shape |
| GMRS voice refuse | `voice_link_allowed`, validators on `LinkConnect` / `tg.join` | Matches ADR 0010 |

## Wire reminder

- **Media plane:** binary only (no JSON/CBOR in the audio loop).
- **Control / presence / telemetry:** same logical maps; **CBOR on the wire**,
  JSON for fixtures and debug (`model_dump_json`).
- Relays see ciphertext after handshake; they never own PTT.
- Local core still decides whether remote `keyup` keys RF.

## Spikes (still not production)

| Spike | What it proves |
| --- | --- |
| `spikes/arc_lan_loopback_spike.py` | Clear media + signaling round-trip on localhost |
| `spikes/arc_secure_lan_spike.py` | Noise XX handshake + AEAD media (`ENCRYPTED`); LPCM LAN stand-in |
| `spikes/arc_noise_xx.py` | Spike-only Noise_XX_25519_ChaChaPoly_SHA256 helper (`cryptography`) |
| `spikes/arc_opus_cbor_relay_spike.py` | Opus NB when libopus is present (else LPCM), CBOR signaling, outbound `ARCR` relay (ciphertext-only payload) |
| `contracts.arc_cbor` | Minimal CBOR for signaling maps |

## Conformance harness v0

Named case IDs live in
[arc-conformance-v0.md](../research/arc-conformance-v0.md) and
`tests/contracts/test_arc_conformance_v0.py` (media, GMRS refuse, CBOR, Noise
AEAD, opaque `ARCR` relay, no production import of `contracts.arc` yet). Still
not an OEM cert suite.

## Scaffold + peer key path (disabled by default)

| Piece | Notes |
| --- | --- |
| Config facet `arc` | `arc_enabled` (default false), site id, spike flag, pinned `arc_peer_*`, `arc_listen_port` |
| `api.arc_module.ArcModule` | Status + optional localhost spike |
| `api.arc_peer.ArcPeerSession` | KEYUP → `RemoteKeyed`; LPCM/Opus NB RX → `set_arc`; TX via `drain_outbound` |
| `api.arc_opus` | Optional ctypes libopus binder (None when absent; LPCM still works) |
| `api.arc_noise` | Noise_XX via `noiseprotocol` (replaces spike in production) |
| `api.arc_transport.ArcUdpTransport` | UDP bind + `arc_noise`; optional outbound ARCR wrap; 20 ms TX loop |
| `api.arc_relay.ArcRelayServer` | Optional self-hosted `ARCR` relay: unicast + talkgroup fanout (ciphertext-opaque) |
| `GET /api/arc` | Auth status; peer + transport + relay rows when configured |
| Dashboard `/arc` | Mantine status + config (Integrations → Arc); polls `GET /api/arc` |
| `GET /api/arc/meshtastic` | Meshtastic bridge status (also nested as `meshtastic` on `GET /api/arc`) |
| Config `arc_meshtastic_*` | Enable + TCP (default) / serial prefs; optional `[meshtastic]` extra opens client |

Session becomes ready after Noise completes (or test hook). Direct path pins
peer host/port; outbound-relay path uses `arc_outbound_relay_*` + site ids and
wraps Noise/media in opaque ARCR. Production crypto is `noiseprotocol` via
`api.arc_noise`. Bidirectional media for LPCM 8 kHz, Opus NB, and Opus WB
(16 kHz) when libopus is present. TX preference is `arc_tx_codec` (`opus_nb` default).

## Decisions accepted (docs)

- OpenArc CA / public revoke — **accepted** ADR
  [0014](../adr/0014-openarc-ca-and-revoke.md) (v1 = pin/TOFU + local deny)
- Talkgroup id space — **accepted** ADR
  [0015](../adr/0015-arc-talkgroup-id-space.md) (separate Arc namespace; operator-local)
- OEM kit legal defaults — **accepted** ADR
  [0016](../adr/0016-openarc-oem-kit-legal.md) (Apache-2.0 engineering default; counsel
  gates remain before any public kit / mark)

## Gateway lab auto-bind (ADR 0013)

Mixer slots auto-attach when `arc_*_gateway_enabled` via
`ArcModule.reconcile_gateway_link_audio`. Lab UDP faces also reconcile from
config (`arc_*_lab_usrp_listen` / `_node` / `_arc_peer` as `host:port`) via
`reconcile_gateway_labs` — enable alone does **not** open sockets; empty
node/peer keeps lab off. See ADR
[0013](../adr/0013-arc-gateway-lab-autobind.md).

## Concurrent peers

Enabled rows in `arc_peers` each get a pairwise Noise session on the shared
`arc_listen_port` (`api.arc_hub.ArcUdpHub`). RX mixes into one `LinkAudio` bus;
TX fans the same radio blocks to every session-ready peer. Core `link_event`
is OR across peers (one `LINK_ARC_NODE`).

## Ops hardening (ADR 0011)

- Local deny-list: `arc_deny_site_ids` / `arc_deny_pubkey_hashes` on session setup
- `session.hello` advertises `arc_version`; major mismatch → `session.reject`
  `version.unsupported` and tear-down
- Link state `up` | `degraded` | `down` from loss/jitter thresholds
- Per-peer handshake / media rate limits
- `arc_accept_dtmf_from_link` default **false** (remote DTMF must not key macros)

Related research: [arc-threat-model.md](../research/arc-threat-model.md),
[arc-conformance-v1.md](../research/arc-conformance-v1.md),
[arc-two-site-bench.md](../research/arc-two-site-bench.md),
[arc-command-mobile-inventory.md](../research/arc-command-mobile-inventory.md)
(ADR [0017](../adr/0017-arc-command-mobile-clients.md), epic #521 / #522).
Handset operator wire (not site-to-site Arc): [arc-command-client.md](arc-command-client.md)
(epic #521 / #523).
Meshtastic dashboard telemetry card has landed (#428).
