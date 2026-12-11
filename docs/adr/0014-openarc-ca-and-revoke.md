# ADR 0014: OpenArc CA ownership and public revoke

Status: **accepted** (2026-12-11, issue #393). Extends ADR 0010 / 0011.
Maintainer accepted the proposed path after lab deploy closed backlog item 8.

## Context

ADR 0011 chose **TOFU/pins first**; club CA later. Operators and OEMs still need
a path to rotate compromised site keys and publish denies without waiting for
every peer to re-pin by hand. Ownership of a public OpenArc CA (who signs,
who hosts revoke, who pays) is undecided.

## Decisions

1. **v1 stays pin/TOFU + local deny-lists** (`arc_deny_site_ids` /
   `arc_deny_pubkey_hashes`). No public CA required to run MOR Arc.
2. **Club / OEM intermediate CA** is optional and out-of-band: operators may
   issue site certs themselves; MOR does not become a public CA in v1.
3. **Public OpenArc revoke / deny feed** (if pursued) is a **hosted signed
   deny-list**, not OCSP-on-the-audio-path. Fetch is best-effort, bounded,
   never blocks PTT/TOT/ID. Local deny always wins over a stale feed.
4. **Let's Encrypt** remains for HTTPS dashboards only — not Arc site identity
   (ADR 0011).

## Checklist (maintainer)

- [x] Accept pin/TOFU + local deny as the only v1 path
- [x] Defer public CA ownership / trademark / fee schedule
- [x] Agree hosted deny-list (if any) is non-blocking and signed
- [ ] Amend if club-CA-on-by-default is preferred (not chosen)

## Non-goals

- Blocking RF or handshake on CA/network failure
- Putting revoke checks inside the 20 ms media path
- Requiring LE client certs for Arc Noise
