"""Audited Arc link.* → foreign connect/disconnect mirror (#393 phase 4).

Shared by DMR and EchoLink OpenArc gateway profiles. Inject-only clients.
Never owns GPIO/PTT. Never runs DTMF macros / rpt fun. disconnect_all off
unless explicitly allowed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from contracts.arc import LinkConnect, LinkDisconnect, LinkDisconnectAll, LinkMode, ServiceClass

GMRS_REFUSE = "gmrs_voice_refused"
DISCONNECT_ALL_REFUSED = "link_disconnect_all_refused"
BAD_TARGET = "link_target_invalid"
MIRROR_OFF = "link_mirror_disabled"
NOT_ECHOLINK = "echolink_node_invalid"


class LinkTargetCommands(Protocol):
    async def connect_target(self, target_id: str, monitor: bool = False) -> None: ...

    async def disconnect_target(self, target_id: str) -> None: ...

    async def disconnect_all(self) -> None: ...


@dataclass
class LinkMirrorPolicy:
    """Audited allow-list for Arc → foreign link actions."""

    enabled: bool = False
    allow_disconnect_all: bool = False
    # Optional Arc talkgroup_id → foreign target id. Empty = use talkgroup digits.
    talkgroup_to_target: dict[int, str] = field(default_factory=dict)
    # When True, mapped targets must be ASL EchoLink form (7 digits starting with 3).
    require_echolink_node: bool = False
    profile: str = "openarc.link.v0"


@dataclass
class LinkMirrorResult:
    ok: bool
    action: str
    target_id: str = ""
    reason: Optional[str] = None


def target_for_talkgroup(talkgroup_id: int, policy: LinkMirrorPolicy) -> Optional[str]:
    """Map Arc talkgroup_id to a foreign target id (digits only)."""
    if talkgroup_id <= 0:
        return None
    mapped = policy.talkgroup_to_target.get(int(talkgroup_id))
    if mapped is not None:
        target = str(mapped).strip()
    else:
        target = str(int(talkgroup_id))
    if not target.isdigit():
        return None
    if policy.require_echolink_node:
        # ASL EchoLink stations: 3 + zero-padded 6-digit node → 7 digits, leading 3.
        if len(target) != 7 or not target.startswith("3"):
            return None
    return target


class ArcLinkMirror:
    """Applies Arc link.* signals to an injected foreign link client."""

    def __init__(
        self,
        *,
        policy: LinkMirrorPolicy | None = None,
        client: LinkTargetCommands | None = None,
    ) -> None:
        self.policy = policy or LinkMirrorPolicy()
        self._client = client
        self.last_result: Optional[LinkMirrorResult] = None
        self.commands: list[tuple[str, str]] = []

    def attach(self, client: LinkTargetCommands | None) -> None:
        self._client = client

    @property
    def attached(self) -> bool:
        return self._client is not None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.policy.enabled,
            "attached": self.attached,
            "allow_disconnect_all": self.policy.allow_disconnect_all,
            "mapped_talkgroups": len(self.policy.talkgroup_to_target),
            "require_echolink_node": self.policy.require_echolink_node,
            "profile": self.policy.profile,
            "last": None
            if self.last_result is None
            else {
                "ok": self.last_result.ok,
                "action": self.last_result.action,
                "target_id": self.last_result.target_id,
                "reason": self.last_result.reason,
            },
            "note": (
                "Phase 4: Arc link.connect/disconnect → injected foreign client. "
                "No rpt fun/DTMF. disconnect_all off unless allowed."
            ),
        }

    async def handle_arc_signal(self, message: Any) -> LinkMirrorResult:
        if isinstance(message, LinkConnect):
            return await self.connect_from_arc(message)
        if isinstance(message, LinkDisconnect):
            return await self.disconnect_from_arc(message)
        if isinstance(message, LinkDisconnectAll):
            return await self.disconnect_all_from_arc(message)
        result = LinkMirrorResult(ok=False, action="ignored", reason="not_a_link_signal")
        self.last_result = result
        return result

    async def connect_from_arc(self, message: LinkConnect) -> LinkMirrorResult:
        if message.service_class is ServiceClass.GMRS:
            return self._fail("connect", GMRS_REFUSE)
        if not self.policy.enabled:
            return self._fail("connect", MIRROR_OFF)
        target = target_for_talkgroup(int(message.talkgroup_id or 0), self.policy)
        if not target:
            reason = NOT_ECHOLINK if self.policy.require_echolink_node else BAD_TARGET
            return self._fail("connect", reason)
        if self._client is None:
            return self._fail("connect", "link_not_attached", target)
        monitor = message.mode is LinkMode.MONITOR
        await self._client.connect_target(target, monitor=monitor)
        return self._ok("connect_monitor" if monitor else "connect", target)

    async def disconnect_from_arc(self, message: LinkDisconnect) -> LinkMirrorResult:
        if not self.policy.enabled:
            return self._fail("disconnect", MIRROR_OFF)
        target = target_for_talkgroup(int(message.talkgroup_id or 0), self.policy)
        if not target:
            reason = NOT_ECHOLINK if self.policy.require_echolink_node else BAD_TARGET
            return self._fail("disconnect", reason)
        if self._client is None:
            return self._fail("disconnect", "link_not_attached", target)
        await self._client.disconnect_target(target)
        return self._ok("disconnect", target)

    async def disconnect_all_from_arc(self, message: LinkDisconnectAll) -> LinkMirrorResult:
        del message
        if not self.policy.enabled:
            return self._fail("disconnect_all", MIRROR_OFF)
        if not self.policy.allow_disconnect_all:
            return self._fail("disconnect_all", DISCONNECT_ALL_REFUSED)
        if self._client is None:
            return self._fail("disconnect_all", "link_not_attached")
        await self._client.disconnect_all()
        return self._ok("disconnect_all")

    def _ok(self, action: str, target: str = "") -> LinkMirrorResult:
        self.commands.append((action, target))
        result = LinkMirrorResult(ok=True, action=action, target_id=target)
        self.last_result = result
        return result

    def _fail(self, action: str, reason: str, target: str = "") -> LinkMirrorResult:
        result = LinkMirrorResult(ok=False, action=action, target_id=target, reason=reason)
        self.last_result = result
        return result
