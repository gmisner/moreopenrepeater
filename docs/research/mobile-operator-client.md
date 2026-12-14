# Mobile / iPad operator client (#486)

Status: **spike verified** (2026-12-12). Approach chosen 2026-12-11; lab phone
check confirmed Add to Home Screen + Listen under the existing Mantine
dashboard — not a separate native RF stack.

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
(tokens / roles); no new phone-only TX owner. The **Listen live** page is
receive-only and says so on screen.

## Spike goals

1. iPhone + iPad Safari (portrait + landscape): login, Dashboard status, Listen
2. Standalone display (`display: standalone`) + apple-touch meta / safe areas
3. Document “Add to Home Screen” for operators
4. Phone tab bar: Dashboard · Activity · Listen · Links (+ More) — also on
   `/listen`, installed PWA, and touch tablets through ~iPad Pro landscape
   (`max-width: 90em` + coarse pointer; not mouse desktops)

## Install on iPhone / iPad (operator)

1. Open the dashboard on Tailscale or LAN HTTPS (or HTTP on the LAN) in **Safari**.
2. Sign in as usual.
3. Tap **Share** → **Add to Home Screen** → Add.
4. Open the **MOR** icon. It should run without Safari chrome (`standalone`).
5. Use the bottom tab bar for Dashboard / Activity / Listen / Links. **More**
   opens the full nav (including Arc, APRS map, settings).

Listen is receive-only. There is no phone control that owns the transmitter.

## Non-goals (v1)

- Replacing the full config surface with a phone-only redesign
- App Store packaging / OEM cert
- Offline mesh / Arc map as a day-one requirement

## Cross-links

- Issue: [#486](https://github.com/gmisner/moreopenrepeater/issues/486)
- Parent research: [#393](https://github.com/gmisner/moreopenrepeater/issues/393)
- ARC Command epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521) and proposed ADR
  [0017](../adr/0017-arc-command-mobile-clients.md) ([#522](https://github.com/gmisner/moreopenrepeater/issues/522)) —
  **native dispatch is not approved**; this PWA path stays the supported baseline.
- UI rules: [dashboard-ui.md](../agents/dashboard-ui.md)
