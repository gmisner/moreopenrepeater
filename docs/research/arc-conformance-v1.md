# Arc conformance harness v1

Issue [#393](https://github.com/gmisner/moreopenrepeater/issues/393). Extends
[arc-conformance-v0.md](arc-conformance-v0.md) with signal-plane and peer-identity
cases. **Still not** an OEM certification suite — stable case IDs only
([arc-oem-kit-outline.md](arc-oem-kit-outline.md)).

Executable coverage (target): `tests/contracts/test_arc_conformance_v1.py`
(will exist alongside the v0 file; land with the harness PR).

## Scope

| In v1 | Out of v1 |
| --- | --- |
| Noise IK round-trip (when peer static known) | Public OpenArc CA / revoke |
| Peer pin / fingerprint status (no raw keys in logs) | Gateway adapters |
| Concurrent N-peer sessions (hub + status) | Decrypting SFU / conference mixer |
| `presence.announce` on signal plane | Live RF / GPIO |
| Talkgroup join signal | Hosted directory SaaS |
| `telemetry.report` on signal plane | Deny-list disconnect (ADR 0011 §9) |
| Two-site localhost bench exits 0 | |

v0 cases ARC-C-001…010 remain normative; v1 adds ARC-C-011…016.

## Cases

| ID | Normative claim | How checked |
| --- | --- | --- |
| ARC-C-011 | Noise **IK** handshake + AEAD media/signaling round-trip when initiator has peer static pubkey | `api.arc_noise` / transport unit or spike |
| ARC-C-012 | Peer pin / fingerprint status exposed; logs and status **omit raw private keys** (fingerprints OK) | API status + log redaction scan |
| ARC-C-013 | `presence.announce` encodes/decodes over the signal plane (CBOR + `arc.signal` AD when encrypted) | contracts + peer/session |
| ARC-C-014 | Talkgroup join signal (`tg.join` / accept-reject path) round-trips; GMRS still refuses voice | contracts + validators |
| ARC-C-015 | `telemetry.report` on the signal plane (Meshtastic phase 3 path already emits when peer up) | contracts + bridge/peer |
| ARC-C-016 | Two-site localhost bench (`spikes/arc_two_site_bench.py`) completes Noise + presence and **exits 0** | bench script |

## Status vs landed code

| Case | Notes |
| --- | --- |
| 011 | IK support is **in progress** under #393; XX remains the day-one baseline (ADR 0010) |
| 012 | Fingerprint fields expanding on transport/peer status; treat as **in progress** until the test locks redaction |
| 013–014 | Contract types exist; wire emit/coverage **in progress** / partial |
| 015 | Phase 3 Meshtastic → `telemetry.report` **landed** on `main`; harness case still to pin |
| 016 | Bench script + case **planned** — see [arc-two-site-bench.md](arc-two-site-bench.md) |

Do not treat a green local edit as “OEM ready.”

## Running

```bash
pytest tests/contracts/test_arc_conformance_v0.py tests/contracts/test_arc_conformance_v1.py -q
```

Optional bench (also covered by ARC-C-016 when wired):

```bash
python spikes/arc_two_site_bench.py
```

Skip cleanly when optional deps are absent, same policy as v0.

## Next (deferred)

- Version-major reject, degraded thresholds, deny-list disconnect (ADR 0011)
- DTMF-from-link default-off assertion
- Deny-list disconnect (ADR 0011 §9)
- OEM cert freeze (legal gate)
