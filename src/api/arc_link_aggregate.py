"""Aggregate Arc peer link/key events onto one LINK_ARC_NODE (#393).

Each pairwise session still tracks its own linked/keyed flags. The core only
sees OR across ready peers so one peer dropping does not unkey the mesh while
another is still up. Never owns GPIO/PTT.
"""
from __future__ import annotations

from typing import Protocol

from controller.events import LinkStateChanged, RemoteKeyed

from .service import LINK_ARC_NODE


class _LinkEventSink(Protocol):
    def handle_link_event(self, event: object) -> None: ...


class ArcAggregateSink:
    """Fan-in sink: per-peer sessions report here; aggregate emits to the core."""

    def __init__(self, inner: _LinkEventSink) -> None:
        self._inner = inner
        self._linked: dict[str, bool] = {}
        self._keyed: dict[str, bool] = {}
        self._agg_linked = False
        self._agg_keyed = False

    def bind(self, peer_key: str) -> "_PeerSlotSink":
        key = str(peer_key or "").strip() or "peer"
        self._linked.setdefault(key, False)
        self._keyed.setdefault(key, False)
        return _PeerSlotSink(self, key)

    def drop(self, peer_key: str) -> None:
        key = str(peer_key or "").strip() or "peer"
        self._linked.pop(key, None)
        self._keyed.pop(key, None)
        self._emit_aggregate()

    def _set_linked(self, peer_key: str, linked: bool) -> None:
        self._linked[peer_key] = bool(linked)
        if not linked:
            self._keyed[peer_key] = False
        self._emit_aggregate()

    def _set_keyed(self, peer_key: str, keyed: bool) -> None:
        self._keyed[peer_key] = bool(keyed)
        if keyed:
            self._linked[peer_key] = True
        self._emit_aggregate()

    def _emit_aggregate(self) -> None:
        want_linked = any(self._linked.values())
        want_keyed = any(self._keyed.values())
        if want_linked != self._agg_linked:
            self._agg_linked = want_linked
            if not want_linked and self._agg_keyed:
                self._agg_keyed = False
                self._inner.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=False))
            self._inner.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=want_linked))
        if want_keyed != self._agg_keyed:
            self._agg_keyed = want_keyed
            if want_keyed and not self._agg_linked:
                self._agg_linked = True
                self._inner.handle_link_event(LinkStateChanged(node_id=LINK_ARC_NODE, linked=True))
            self._inner.handle_link_event(RemoteKeyed(node_id=LINK_ARC_NODE, keyed=want_keyed))


class _PeerSlotSink:
    """Per-session sink that updates the aggregate without double-emitting."""

    def __init__(self, aggregate: ArcAggregateSink, peer_key: str) -> None:
        self._aggregate = aggregate
        self._peer_key = peer_key

    def handle_link_event(self, event: object) -> None:
        if isinstance(event, LinkStateChanged):
            self._aggregate._set_linked(self._peer_key, bool(event.linked))
            return
        if isinstance(event, RemoteKeyed):
            self._aggregate._set_keyed(self._peer_key, bool(event.keyed))
