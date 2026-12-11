# ADR 0016: OpenArc OEM kit legal defaults

Status: **accepted** for engineering defaults (2026-12-11, issue #393). Extends
[arc-oem-kit-outline.md](../research/arc-oem-kit-outline.md).
**Not legal advice.** Counsel must still sign off before any public kit, cert
mark filing, or reference-lib license text ships.

## Context

OpenArc aims to give OEMs a versioned interconnect without GPL AllStar/EchoLink
in the reference stack. The research outline lists license options and a
placeholder **OpenArc Certified** mark. Nothing is filed or frozen.

## Decisions (engineering; pending counsel)

1. **Reference library + conformance runner license: Apache-2.0** as the
   default recommendation (patent grant; OEM-friendly). MIT remains acceptable
   if counsel prefers smaller text. Avoid GPLv2/v3 for the extractable lib.
2. **Full MOR controller license stays as today** — only the extractable
   protocol library + harness need the OEM-friendly choice.
3. **“OpenArc Certified”** remains a **placeholder mark name**; no filing,
   fee schedule, or logo until trademark search + counsel.
4. **Conformance v0/v1 harnesses are not certification.** Passing MOR pytest
   is not “OpenArc Certified.” OEM cert requires a frozen case set + process
   (outline § “OpenArc Certified”).
5. **No public OEM offer** until counsel signs off on license text + mark
   process (this ADR freezes the engineering recommendation only).

## Checklist (maintainer + counsel)

- [x] Confirm Apache-2.0 (or MIT) as the engineering default for reference lib
- [x] Confirm MOR app license unchanged
- [ ] Trademark search for OpenArc Certified / Arc Certified *(counsel)*
- [ ] Decide whether cert process is in-house or third-party lab *(counsel)*
- [ ] Explicit go/no-go on publishing an OEM kit page *(counsel + maintainer)*

## Non-goals

- Copying `app_rpt` / `chan_echolink` into the reference lib
- Claiming certification from CI green alone
- Shipping mark assets in this ADR
