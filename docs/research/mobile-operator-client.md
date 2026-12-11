# Mobile / iPad operator client (#486)

Status: **approach chosen** (2026-12-11). Spike in progress under the existing
Mantine dashboard — not a separate native RF stack.

## Decision

**v1 = installable PWA / mobile-web shell** over the current dashboard
(`frontend/` → `web/dist`), reachable on Tailscale / LAN with the same login.

| Option | Verdict |
| --- | --- |
| **PWA / Safari + “Add to Home Screen”** | **Chosen** — reuses auth, status, listen, Arc; ships with dashboard builds |
| Capacitor / hybrid shell | Deferred — only if PWA install UX fails on target iPads |
| Native SwiftUI | Out of scope for v1 |

## Radio safety

The phone **never owns** local TOT, ID, or PTT/GPIO. It is a remote operator
surface only. Accidental key-up paths stay gated the same way as desktop
(tokens / roles); no new phone-only TX owner.

## Spike goals

1. iPhone + iPad Safari (portrait + landscape): login, Dashboard status, Listen
2. Standalone display (`display: standalone`) + apple-touch meta / safe areas
3. Document “Add to Home Screen” for operators
4. Keep phone tab bar as the four most-used destinations (`nav.ts` `TABBAR`)

## Non-goals (v1)

- Replacing the full config surface with a phone-only redesign
- App Store packaging / OEM cert
- Offline mesh / Arc map as a day-one requirement

## Cross-links

- Issue: [#486](https://github.com/gmisner/moreopenrepeater/issues/486)
- Parent research: [#393](https://github.com/gmisner/moreopenrepeater/issues/393)
- UI rules: [dashboard-ui.md](../agents/dashboard-ui.md)
