# ADR 0015: Arc talkgroup id space

Status: **accepted** (2026-12-11, issue #393). Extends ADR 0010 / 0011.
Maintainer accepted the proposed path after lab deploy closed backlog item 9.

## Context

Arc wire uses **issued `u32` site and talkgroup ids** (ADR 0010/0011). Mapping
tables already exist for gateway mirrors (ASL node digits, DMR talkgroups,
EchoLink `3xxxxxx`). Open questions: who issues ids, whether BrandMeister /
AllStar numbers are reused on the Arc face, and how collisions are avoided
across clubs.

## Decisions

1. **Arc talkgroup ids are a separate namespace** from DMR TG / ASL node /
   EchoLink node numbers. Gateways translate via explicit maps
   (`arc_*_talkgroup_map`); bare numeric coincidence is not identity.
2. **v1 issuance is operator-local:** clubs pick `u32` ids for their mesh;
   no global Arc registry in v1. Document collision risk on interconnect.
3. **Reserved ranges (informative, not enforced in code yet):**
   - `0` — unset / local-only / refuse default for GMRS voice
   - `1…999` — lab / documentation examples
   - `1000…0x7FFFFFFF` — operator-issued
   - High bit reserved for future federated/registry-issued space
4. **Gateway maps stay config**, not discovered from foreign networks.

## Checklist (maintainer)

- [x] Accept separate Arc namespace + explicit gateway maps
- [x] Accept operator-local issuance for v1 (no global registry)
- [x] Accept reserved ranges (informative; code enforcement later if needed)
- [x] Future public TG directory is **out of scope for v1** (revisit with OpenArc kit)

## Non-goals

- Importing BrandMeister TG semantics as normative Arc
- Auto-allocating ids from a cloud service in v1
- Encoding callsigns inside the `u32`
