# Arc conformance harness v0

Issue [#393](https://github.com/gmisner/moreopenrepeater/issues/393). Stage 5
companion to the outbound relay spike. **Not** an OEM certification suite yet —
stable case IDs over the draft contracts and spikes so later OpenArc kits can
grow without renaming.

Executable coverage: `tests/contracts/test_arc_conformance_v0.py`.

## Scope

| In v0 | Out of v0 |
| --- | --- |
| Media `ARC1` framing round-trip | Production Arc module / RF |
| GMRS voice refuse on control + presence | Public CA / revoke |
| CBOR signaling encode/decode | Multi-path ICE |
| Noise XX + AEAD media (`ENCRYPTED`) | Decrypting SFU |
| Outbound `ARCR` relay is ciphertext-opaque | Gateway adapters |
| Core (and non-`arc_peer` API) avoid `contracts.arc` | Dashboards / mockups |

## Cases

| ID | Normative claim | How checked |
| --- | --- | --- |
| ARC-C-001 | Media pack/parse preserves fields; non-`ARC1` eye rejected | contracts |
| ARC-C-002 | `END` unkey without `KEYUP` is representable | contracts |
| ARC-C-003 | GMRS refuses `link.connect` / `tg.join` voice | contracts |
| ARC-C-004 | GMRS cannot advertise `voice_link_allowed` on presence | contracts |
| ARC-C-005 | Session hello/accept/reject round-trip via adapter | contracts |
| ARC-C-006 | Signaling CBOR round-trips typed messages | contracts + `arc_cbor` |
| ARC-C-007 | Secure LAN spike: Noise XX + AEAD media on localhost | spike (needs `cryptography`) |
| ARC-C-008 | Relay forwards opaque bytes; payload need not be `ARC1` | spike |
| ARC-C-009 | Opus/CBOR/relay combined spike returns ok | spike (Opus optional) |
| ARC-C-010 | `src/core` and non-`arc_peer` API do not import `contracts.arc` | static scan |

## Running

```bash
pytest tests/contracts/test_arc_conformance_v0.py -q
```

Spike cases skip cleanly when optional deps (`cryptography`, libopus) are absent,
except where the spike already falls back (LPCM for Opus).

## Next

After ADR 0011 acceptance: add cases for version-major reject, degraded
thresholds, deny-list disconnect, and DTMF-from-link default-off once those
surfaces exist in code.
