from __future__ import annotations

from dataclasses import dataclass
"""ArcConfig: optional Arc inter-repeater link module (ADR 0011)."""


@dataclass(frozen=True)
class ArcConfig:
    # Off by default — no peer sockets, no link_event, no RF path.
    arc_enabled: bool = False
    # Issued u32 site id (0 = unset). Operators / club CA assign; not random mint.
    arc_site_id: int = 0
    # Feature flag: allow running localhost spikes for self-check. Still no peer mesh.
    arc_spike_loopback: bool = False
