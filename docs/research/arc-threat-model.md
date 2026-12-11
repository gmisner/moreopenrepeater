# Arc threat model

Status: research / stage 1 under [#393](https://github.com/gmisner/moreopenrepeater/issues/393).
Normative product decisions: ADR [0010](../adr/0010-arc-inter-repeater-protocol.md),
ops [ADR 0011](../adr/0011-arc-operations-and-placement.md). Related regulatory
issue: [#220](https://github.com/gmisner/moreopenrepeater/issues/220) (OTA RF
encryption). This note records trust boundaries; it is **not** a claim that
every hardening item below has shipped.

## Trust boundaries

| Boundary | Confidentiality | Integrity / auth | Who sees plaintext |
| --- | --- | --- | --- |
| Local RF (Part 97 / Part 95) | **Cleartext** on the air | Callsign ID / CTCSS / local ACL — not crypto | Anyone in RF range; intentional |
| Arc IP backhaul (UDP media + signaling) | **Noise AEAD** after handshake | Mutual site keys (XX day-one; optional IK when peer static known) | End sites only |
| Self-hosted / hosted `ARCR` relay | Ciphertext-opaque payload | Routing metadata only (`from`/`to`/TG) | Relay: headers, not voice/signaling body |
| Arc ↔ legacy gateway (AllStar / EchoLink / DMR) | Breaks Arc AEAD at the adapter | Foreign net’s own auth | Gateway host — **high risk** |
| Dashboard / API / logs | TLS for transport (ops); no session keys in bundles | Admin auth | Operators — redact fingerprints carefully; never raw private keys |

```text
  RF users  --clear--  core (PTT/TOT/ID)  --LinkAudio--  Arc module
                                                         |
                                              Noise AEAD over IP
                                                         |
                                              peer  or  ARCR relay (opaque)
```

## What Arc encrypts (and what it must not)

**In scope for Arc:** confidentiality and mutual authentication of the
**IP interconnect** after Noise completes (`Noise_XX_25519_ChaChaPoly_SHA256`
baseline; optional IK per ADR 0010). Media and CBOR signaling use AEAD with
associated data (`arc.media` / `arc.signal`).

**Out of scope for Part 97 / Part 95:** general OTA RF message-obscuring
encryption. 47 CFR 97.113(a)(4) and 95.1733(a)(3) are the hard stops recorded
in ADR 0010 and [#220](https://github.com/gmisner/moreopenrepeater/issues/220).
Arc must not grow an “encrypt the repeater audio on the air” toggle for
amateur or GMRS. Any future commercial-band profile is a separate, counselled
decision — not this protocol’s default.

**GMRS:** refuse Arc **voice** interconnect when GMRS mode is on
(`voice_link_allowed` / validators). Telemetry/presence policy stays cautious;
voice link stays off.

## Identity: pins, TOFU, CA (deferred)

| Mode | Status | Risk notes |
| --- | --- | --- |
| Pinned peer host/port + static pubkey | In use / expanding | Operator must verify the pin out-of-band |
| Fingerprint status in API (no raw keys in logs) | In progress on #393 | Show hex fingerprints; never private keys or full static secrets |
| TOFU with operator confirmation | ADR 0011 v1 intent | First-seen key needs an explicit accept UX — not “silent trust” |
| Club / OEM intermediate CA | Deferred | Needed for multi-site scale; not required to enable a private mesh |
| Public OpenArc CA + revoke | Proposed ADR [0014](../adr/0014-openarc-ca-and-revoke.md) | v1 stays pin/TOFU + local deny; hosted deny-list non-blocking if pursued |

## Relays and gateways

- **Relay:** forwards opaque `ARCR` bytes. Must not decrypt media or signaling.
  Compromise of a relay → traffic analysis and routing abuse, not voice
  plaintext (assuming AEAD holds and endpoints pin correctly).
- **Gateway (Arc ↔ AllStar / …):** necessarily sees **plaintext** (or
  re-encodes under a foreign protocol). Treat the gateway host as a trusted
  computing base equal to running ASL on-box today. Do not market gateways as
  end-to-end Arc confidentiality. Scaffold plan:
  [arc-allstar-gateway.md](arc-allstar-gateway.md).

## Radio safety (normative)

Local repeating, ID, TOT, and safe PTT **never depend on Arc**, a relay, a
directory, FastAPI, or the dashboard. Path death, auth failure, deny-list hit,
or GMRS refuse → drop link audio / unkey grant; never stick RF. Core remains
the only PTT authority; Arc only produces `RemoteKeyed` / `link_event` like
AllStar.

## Abuse and observability

Bound handshake, control, and media rates per peer (ADR 0011). Abuse response
is disconnect — never key RF. Structured events redact secrets; omit audio and
DTMF content by default (#221).

## Cross-links

- ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) — encrypt IP on; RF
  obscure off; GMRS voice refuse; ciphertext-only relay
- ADR [0011](../adr/0011-arc-operations-and-placement.md) — pins/TOFU first;
  no public CA required for v1; key material out of logs/bundles
- [#220](https://github.com/gmisner/moreopenrepeater/issues/220) — OTA RF
  encryption feasibility (separate from Arc IP AEAD)
- [#393](https://github.com/gmisner/moreopenrepeater/issues/393) — Arc research
  + implementation track
- Contracts: [arc.md](../contracts/arc.md)
