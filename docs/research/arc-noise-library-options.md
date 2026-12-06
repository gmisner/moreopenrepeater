# Arc Noise library options

Status: research / maintainer pick. Parent [#393](https://github.com/gmisner/moreopenrepeater/issues/393),
ADR [0010](../adr/0010-arc-inter-repeater-protocol.md) (Noise XX + optional IK).

Production Arc still uses the spike helper
[`spikes/arc_noise_xx.py`](../../spikes/arc_noise_xx.py) loaded by
`api.arc_transport`. That proves localhost XX + ChaChaPoly; it is **not** a
vetted Noise implementation and must not be treated as OpenArc crypto.

## Requirements (must)

| Need | Why |
| --- | --- |
| `Noise_XX_25519_ChaChaPoly_SHA256` | ADR 0010 baseline |
| Optional IK later | Same ADR; not day-one |
| Python 3.11–3.14 on amd64 + arm64 | MOR CI + Pi |
| Works with existing `cryptography` (or a clear second dep) | API image already has `cryptography` |
| Interop vectors | Against a second implementation (snow / noise-c / another Python) |
| No blocking work on the real-time audio path | Handshake off the mixer thread (already true for transport) |

## Candidates

### A. `noiseprotocol` (plizonczyk)

- PyPI: `noiseprotocol`; uses `cryptography` backends.
- Pattern: `NoiseConnection.from_name(b"Noise_XX_25519_ChaChaPoly_SHA256")`.
- Age: long-standing Python Noise port; widely referenced.
- Risk: maintenance cadence; confirm revision (32/33/34) vs Noise spec we pin.
- Fit: smallest change from spike shapes (write/read message → CipherState).

### B. `noiseframework` (Julius Pleunes)

- PyPI: `noiseframework` (≥1.3, Nov 2025); also depends on `cryptography`.
- API: `NoiseHandshake("Noise_XX_25519_ChaChaPoly_SHA256")` → `to_transport()`.
- Age: **new** (created mid-November 2025). Fast iteration, little field history.
- Risk: supply-chain / review depth for a crypto handshake library this young.
- Fit: clean API; still needs vector interop before production import.

### C. Keep spike + formalize later (status quo)

- Keep `spikes/arc_noise_xx.py` behind the Arc module until a pick lands.
- Document that Arc peer crypto is **experimental / spike-grade** in ops docs.
- Risk: false confidence if operators enable Arc before a vetted swap.
- Fit: zero new dep; blocks claiming OpenArc readiness.

### D. FFI to `snow` (Rust) or `noise-c`

- Strongest crypto reputation; Pi wheels / build cost matter.
- Risk: packaging and ABI on Raspberry Pi; CI matrix.
- Fit: best long-term OpenArc reference lib candidate; heavier than A/B for MOR-in-tree.

## Non-candidates (for now)

| Option | Why not |
| --- | --- |
| `dissononce` | Stale (last meaningful push ~2022); Python upper bound historically tight |
| Hand-rolled HKDF forever | Spike only; no OpenArc claim |
| mTLS-first | Rejected in ADR 0010 |

## Recommendation (draft — needs maintainer)

1. **Short term:** stay on C (spike) with explicit “not production crypto” labeling (already in spike module docstring).
2. **Next code slice after pick:** wrap **A (`noiseprotocol`)** behind a thin `api.arc_noise` facade matching today’s handshake/cipher hooks, with interop tests vs the spike (then drop spike import from transport).
3. **Revisit B or D** only if A fails vectors, arm64, or maintenance.

Do **not** swap production transport until the pick is accepted and vectors pass.

## Maintainer checklist

- [ ] Pick A / B / C / D (or amend)
- [ ] Pin Noise protocol revision string for OpenArc
- [ ] Require interop fixture set before deleting spike load path
- [ ] Confirm no new GPL / copyleft dep into the API image

## Follow-up PR shape (after pick)

1. Add chosen dependency to API extras / lockfile.
2. `api.arc_noise` facade (`Handshake`, `CipherState`) used by `arc_transport`.
3. Conformance case: XX handshake + AEAD round-trip vs spike or second impl.
4. Remove production import of `spikes/arc_noise_xx.py` (keep spike file for labs).
