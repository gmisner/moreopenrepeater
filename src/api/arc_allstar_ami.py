"""Arc link.* ↔ AllStar AMI ilink mirror (#393 phase 4).

Translate-only control plane. Never owns GPIO/PTT. Never runs `rpt fun`
(DTMF macros). Default policy refuses disconnect-all unless explicitly allowed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from contracts.arc import LinkConnect, LinkDisconnect, LinkDisconnectAll, LinkMode, ServiceClass
from controller.events import ControllerEvent, LinkStateChanged, RemoteKeyed

GMRS_REFUSE = "gmrs_voice_refused"
DISCONNECT_ALL_REFUSED = "ami_disconnect_all_refused"
BAD_NODE = "ami_node_invalid"
MIRROR_OFF = "ami_mirror_disabled"


class AmiLinkCommands(Protocol):
    async def connect_node(self, node_id: str, monitor: bool = False) -> None: ...

    async def disconnect_node(self, node_id: str) -> None: ...

    async def disconnect_all(self) -> None: ...


@dataclass
class AmiMirrorPolicy:
    """Audited allow-list for Arc → AMI actions."""

    enabled: bool = False
    allow_disconnect_all: bool = False
    # Optional Arc talkgroup_id → ASL node number. Empty = use talkgroup_id digits.
    talkgroup_to_node: dict[int, str] = field(default_factory=dict)


@dataclass
class AmiMirrorResult:
    ok: bool
    action: str
    asl_node: str = ""
    reason: Optional[str] = None


def asl_node_for_talkgroup(talkgroup_id: int, policy: AmiMirrorPolicy) -> Optional[str]:
    """Map Arc talkgroup_id to an AllStar node number (digits only)."""
    if talkgroup_id <= 0:
        return None
    mapped = policy.talkgroup_to_node.get(int(talkgroup_id))
    if mapped is not None:
        node = str(mapped).strip()
    else:
        node = str(int(talkgroup_id))
    if not node.isdigit():
        return None
    return node


class ArcAllStarAmiMirror:
    """Applies Arc link.* signals to an injected NodeLink-style AMI client."""

    def __init__(
        self,
        *,
        policy: AmiMirrorPolicy | None = None,
        client: AmiLinkCommands | None = None,
    ) -> None:
        self.policy = policy or AmiMirrorPolicy()
        self._client = client
        self.last_result: Optional[AmiMirrorResult] = None
        self.commands: list[tuple[str, str]] = []  # (action, node) for tests / status

    def attach(self, client: AmiLinkCommands | None) -> None:
        self._client = client

    @property
    def attached(self) -> bool:
        return self._client is not None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.policy.enabled,
            "attached": self.attached,
            "allow_disconnect_all": self.policy.allow_disconnect_all,
            "mapped_talkgroups": len(self.policy.talkgroup_to_node),
            "last": None
            if self.last_result is None
            else {
                "ok": self.last_result.ok,
                "action": self.last_result.action,
                "asl_node": self.last_result.asl_node,
                "reason": self.last_result.reason,
            },
            "note": (
                "Phase 4: Arc link.connect/disconnect → AMI ilink 3|2|1. "
                "No rpt fun / DTMF. disconnect_all off unless allowed."
            ),
        }

    async def handle_arc_signal(self, message: Any) -> AmiMirrorResult:
        if isinstance(message, LinkConnect):
            return await self.connect_from_arc(message)
        if isinstance(message, LinkDisconnect):
            return await self.disconnect_from_arc(message)
        if isinstance(message, LinkDisconnectAll):
            return await self.disconnect_all_from_arc(message)
        result = AmiMirrorResult(ok=False, action="ignored", reason="not_a_link_signal")
        self.last_result = result
        return result

    async def connect_from_arc(self, message: LinkConnect) -> AmiMirrorResult:
        if message.service_class is ServiceClass.GMRS:
            return self._fail("connect", GMRS_REFUSE)
        if not self.policy.enabled:
            return self._fail("connect", MIRROR_OFF)
        node = asl_node_for_talkgroup(int(message.talkgroup_id or 0), self.policy)
        if not node:
            return self._fail("connect", BAD_NODE)
        if self._client is None:
            return self._fail("connect", "ami_not_attached", node)
        monitor = message.mode is LinkMode.MONITOR
        await self._client.connect_node(node, monitor=monitor)
        return self._ok("connect_monitor" if monitor else "connect", node)

    async def disconnect_from_arc(self, message: LinkDisconnect) -> AmiMirrorResult:
        if not self.policy.enabled:
            return self._fail("disconnect", MIRROR_OFF)
        node = asl_node_for_talkgroup(int(message.talkgroup_id or 0), self.policy)
        if not node:
            return self._fail("disconnect", BAD_NODE)
        if self._client is None:
            return self._fail("disconnect", "ami_not_attached", node)
        await self._client.disconnect_node(node)
        return self._ok("disconnect", node)

    async def disconnect_all_from_arc(self, message: LinkDisconnectAll) -> AmiMirrorResult:
        del message  # audited policy only
        if not self.policy.enabled:
            return self._fail("disconnect_all", MIRROR_OFF)
        if not self.policy.allow_disconnect_all:
            return self._fail("disconnect_all", DISCONNECT_ALL_REFUSED)
        if self._client is None:
            return self._fail("disconnect_all", "ami_not_attached")
        await self._client.disconnect_all()
        return self._ok("disconnect_all")

    def _ok(self, action: str, node: str = "") -> AmiMirrorResult:
        self.commands.append((action, node))
        result = AmiMirrorResult(ok=True, action=action, asl_node=node)
        self.last_result = result
        return result

    def _fail(self, action: str, reason: str, node: str = "") -> AmiMirrorResult:
        result = AmiMirrorResult(ok=False, action=action, asl_node=node, reason=reason)
        self.last_result = result
        return result


def arc_control_hints_from_events(events: list[ControllerEvent]) -> list[dict[str, Any]]:
    """Best-effort Arc control hints from AMI-derived controller events (no wire emit)."""
    out: list[dict[str, Any]] = []
    for event in events:
        if isinstance(event, LinkStateChanged):
            out.append(
                {
                    "method": "link.connect" if event.linked else "link.disconnect",
                    "asl_node": str(event.node_id),
                    "keyed": False,
                }
            )
        elif isinstance(event, RemoteKeyed):
            out.append(
                {
                    "method": "remote.keyed",
                    "asl_node": str(event.node_id),
                    "keyed": bool(event.keyed),
                }
            )
    return out
