"""ARC Command handset ↔ Command Hub contracts (ADR 0017, issue #523).

**Draft only.** Nothing in production imports this module yet. Handsets do not
speak Arc `ARC1` site-to-site wire in v1; the hub bridges to per-site management
and core-mediated PTT using existing Arc/API boundaries where applicable.

See docs/contracts/arc-command-client.md.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum, IntEnum
from typing import Annotated, Any, ClassVar, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .common import (
    CODE_PATTERN,
    ID_PATTERN,
    Freshness,
    Message,
    StructuredError,
    UtcDatetime,
    _to_utc,
)
from .transmit import IDEMPOTENCY_KEY_PATTERN, IdempotencyLedger, MAX_LIFETIME

#: Integer on every control message `header.schema_version`.
ARC_COMMAND_SCHEMA_VERSION = 1
#: Negotiated product protocol `major.minor` (draft 0.x until normative freeze).
CLIENT_PROTOCOL_MAJOR = 0
CLIENT_PROTOCOL_MINOR = 1

OPERATOR_REF_PATTERN = r"^[A-Za-z0-9._:@-]{1,128}$"
SITE_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"
CHANNEL_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"
HUB_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"

LEASE_TOKEN_PATTERN = r"^[A-Za-z0-9_-]{16,128}$"
NONCE_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

DEFAULT_HEARTBEAT_INTERVAL_S = 2.0
DEFAULT_HEARTBEAT_MISS_LIMIT = 2
MAX_LEASE_WALL_S = 300.0


class ClientCodec(str, Enum):
    """Handset media wire preference order is hub policy; Opus primary per ADR 0017."""

    OPUS_NB = "opus_nb"
    OPUS_WB = "opus_wb"
    LPCM16_8K = "lpcm16_8k"
    LPCM16_16K = "lpcm16_16k"


class ChannelState(str, Enum):
    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"
    STALE = "stale"


class TxStatus(str, Enum):
    GRANTED = "granted"
    DENIED = "denied"
    DUPLICATE = "duplicate"
    EXPIRED = "expired"
    RELEASED = "released"
    REVOKED = "revoked"


class LeaseScope(str, Enum):
    MONITOR = "monitor"
    PTT_REQUEST = "ptt.request"
    DIRECTORY_READ = "directory.read"


class ProtocolVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    major: int = Field(ge=0, le=255)
    minor: int = Field(ge=0, le=255)


class MediaProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    codec: ClientCodec
    frame_ms: int = Field(default=20, ge=5, le=60)
    sample_rate_hz: int = Field(default=8000, ge=8000, le=48000)


class MediaOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    codecs: list[ClientCodec] = Field(min_length=1, max_length=8)
    frame_ms: int = Field(default=20, ge=5, le=60)


class ChannelRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    channel_id: str = Field(pattern=CHANNEL_REF_PATTERN)
    site_id: str = Field(pattern=SITE_REF_PATTERN)
    label: str = Field(max_length=120)
    talkgroup_id: int = Field(default=0, ge=0, le=0xFFFFFFFF)
    service_class: Literal["amateur", "gmrs", "commercial", "other"] = "amateur"
    ptt_allowed: bool = True
    state: ChannelState = ChannelState.OFFLINE
    freshness: Optional[Freshness] = None


class ClientHello(Message):
    """First control message after transport connect (TLS expected in production)."""

    SCHEMA_VERSION: ClassVar[int] = ARC_COMMAND_SCHEMA_VERSION
    kind: Literal["client.hello"] = "client.hello"
    client_install_id: str = Field(pattern=ID_PATTERN)
    device_model: str = Field(max_length=80)
    protocol: ProtocolVersion
    media_offer: MediaOffer
    #: Opaque operator handle from hub-issued profile — not an Arc site key.
    operator_ref: Optional[str] = Field(default=None, pattern=OPERATOR_REF_PATTERN)
    #: Monotonic per-client boot; pairs with `header.boot_id` for ordering.
    session_boot_id: str = Field(pattern=ID_PATTERN)


class HubWelcome(Message):
    kind: Literal["hub.welcome"] = "hub.welcome"
    hub_id: str = Field(pattern=HUB_REF_PATTERN)
    protocol: ProtocolVersion
    media_profile: MediaProfile
    heartbeat_interval_s: float = Field(default=DEFAULT_HEARTBEAT_INTERVAL_S, gt=0, le=60)
    sites: list[str] = Field(default_factory=list, max_length=64)
    capabilities: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def _reply(self) -> "HubWelcome":
        if self.header.request_id is None:
            raise ValueError("hub.welcome must set header.request_id to client.hello message_id")
        return self


class DirectorySubscribe(Message):
    kind: Literal["directory.subscribe"] = "directory.subscribe"
    channel_ids: list[str] = Field(default_factory=list, max_length=128)
    include_offline: bool = True


class DirectorySnapshot(Message):
    kind: Literal["directory.snapshot"] = "directory.snapshot"
    channels: list[ChannelRef] = Field(max_length=256)
    generated_at: UtcDatetime

    @model_validator(mode="after")
    def _reply(self) -> "DirectorySnapshot":
        if self.header.request_id is None:
            raise ValueError("directory.snapshot must set header.request_id")
        return self


class ClientPresence(Message):
    kind: Literal["presence.client"] = "presence.client"
    foreground: bool = True
    monitoring_channel_ids: list[str] = Field(default_factory=list, max_length=128)


class SitePresenceRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    site_id: str = Field(pattern=SITE_REF_PATTERN)
    state: ChannelState
    last_seen_at: UtcDatetime
    freshness: Freshness
    active_speaker_ref: Optional[str] = Field(default=None, max_length=128)


class SitePresenceBatch(Message):
    kind: Literal["presence.sites"] = "presence.sites"
    rows: list[SitePresenceRow] = Field(max_length=64)


class SessionLeaseGrant(Message):
    kind: Literal["lease.granted"] = "lease.granted"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    expires_at: UtcDatetime
    scopes: list[LeaseScope] = Field(min_length=1, max_length=8)
    heartbeat_interval_s: float = Field(default=DEFAULT_HEARTBEAT_INTERVAL_S, gt=0, le=60)

    @model_validator(mode="after")
    def _lease_window(self) -> "SessionLeaseGrant":
        lifetime = self.expires_at - self.header.emitted_at
        if lifetime <= timedelta(0):
            raise ValueError("expires_at must be after emitted_at")
        if lifetime > timedelta(seconds=MAX_LEASE_WALL_S):
            raise ValueError(f"lease wall is {MAX_LEASE_WALL_S}s")
        return self


class SessionLeaseDenied(Message):
    kind: Literal["lease.denied"] = "lease.denied"
    error: StructuredError

    @model_validator(mode="after")
    def _reply(self) -> "SessionLeaseDenied":
        if self.header.request_id is None:
            raise ValueError("lease.denied must set header.request_id")
        return self


class SessionHeartbeat(Message):
    kind: Literal["session.heartbeat"] = "session.heartbeat"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)


class MediaNegotiate(Message):
    kind: Literal["media.negotiate"] = "media.negotiate"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    offer: MediaOffer


class MediaNegotiateAnswer(Message):
    kind: Literal["media.negotiate.answer"] = "media.negotiate.answer"
    profile: MediaProfile

    @model_validator(mode="after")
    def _reply(self) -> "MediaNegotiateAnswer":
        if self.header.request_id is None:
            raise ValueError("media.negotiate.answer must set header.request_id")
        return self


class TxRequest(Message):
    """Remote PTT intent — core still keys RF after hub/site grant."""

    SCHEMA_VERSION: ClassVar[int] = ARC_COMMAND_SCHEMA_VERSION
    kind: Literal["tx.request"] = "tx.request"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    channel_id: str = Field(pattern=CHANNEL_REF_PATTERN)
    idempotency_key: str = Field(pattern=IDEMPOTENCY_KEY_PATTERN)
    deadline: UtcDatetime
    #: Replay rejection: each request carries a fresh nonce; hub rejects reuse.
    wire_nonce: str = Field(pattern=NONCE_PATTERN)

    @model_validator(mode="after")
    def _deadline_in_range(self) -> "TxRequest":
        lifetime = self.deadline - self.header.emitted_at
        if lifetime <= timedelta(0):
            raise ValueError("deadline must be after emitted_at")
        if lifetime > MAX_LIFETIME:
            raise ValueError(f"deadline may be at most {MAX_LIFETIME} after emitted_at")
        return self

    def is_expired(self, now: datetime) -> bool:
        return _to_utc(now) >= self.deadline


class TxDecision(Message):
    kind: Literal["tx.decision"] = "tx.decision"
    status: TxStatus
    grant_id: Optional[str] = Field(default=None, pattern=ID_PATTERN)
    error: Optional[StructuredError] = None

    @model_validator(mode="after")
    def _fields_match_status(self) -> "TxDecision":
        if self.header.request_id is None:
            raise ValueError("tx.decision must set header.request_id")
        if self.status is TxStatus.GRANTED and self.grant_id is None:
            raise ValueError("granted decision needs grant_id")
        if self.status is TxStatus.DENIED and self.error is None:
            raise ValueError("denied decision needs error")
        return self


class TxRelease(Message):
    kind: Literal["tx.release"] = "tx.release"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    grant_id: str = Field(pattern=ID_PATTERN)
    wire_nonce: str = Field(pattern=NONCE_PATTERN)


ArcCommandMessage = Annotated[
    Union[
        ClientHello,
        HubWelcome,
        DirectorySubscribe,
        DirectorySnapshot,
        ClientPresence,
        SitePresenceBatch,
        SessionLeaseGrant,
        SessionLeaseDenied,
        SessionHeartbeat,
        MediaNegotiate,
        MediaNegotiateAnswer,
        TxRequest,
        TxDecision,
        TxRelease,
    ],
    Field(discriminator="kind"),
]

arc_command_adapter: TypeAdapter[Any] = TypeAdapter(ArcCommandMessage)


def parse_arc_command_message(data: dict[str, Any]) -> Any:
    return arc_command_adapter.validate_python(data)


def negotiate_media(offer: MediaOffer, hub_prefers: list[ClientCodec]) -> MediaProfile:
    """Pick the first codec both sides list; draft helper for fixtures/tests."""
    for codec in hub_prefers:
        if codec in offer.codecs:
            rate = 16000 if codec in (ClientCodec.OPUS_WB, ClientCodec.LPCM16_16K) else 8000
            return MediaProfile(codec=codec, frame_ms=offer.frame_ms, sample_rate_hz=rate)
    raise ValueError("no_codec_overlap")


class ReplayGuard:
    """Reject duplicated `wire_nonce` or `message_id` within a bounded window."""

    def __init__(self, max_entries: int = 4096, ttl_s: float = 3600.0) -> None:
        self.max_entries = max_entries
        self.ttl_s = ttl_s
        self._seen_at: dict[str, datetime] = {}

    def _prune(self, now: datetime) -> None:
        cutoff = _to_utc(now) - timedelta(seconds=self.ttl_s)
        for key in [k for k, ts in self._seen_at.items() if ts < cutoff]:
            del self._seen_at[key]

    def check_and_record(self, key: str, now: datetime) -> bool:
        """Return False if `key` was already seen (replay)."""
        now = _to_utc(now)
        self._prune(now)
        if key in self._seen_at:
            return False
        if len(self._seen_at) >= self.max_entries:
            oldest = min(self._seen_at, key=self._seen_at.__getitem__)
            del self._seen_at[oldest]
        self._seen_at[key] = now
        return True


class LeaseRecord:
    __slots__ = ("token", "expires_at", "scopes", "last_heartbeat_at")

    def __init__(
        self,
        token: str,
        expires_at: datetime,
        scopes: frozenset[LeaseScope],
        last_heartbeat_at: datetime,
    ) -> None:
        self.token = token
        self.expires_at = _to_utc(expires_at)
        self.scopes = scopes
        self.last_heartbeat_at = _to_utc(last_heartbeat_at)

    def is_expired(self, now: datetime) -> bool:
        return _to_utc(now) >= self.expires_at

    def missed_heartbeats(self, now: datetime, interval_s: float, miss_limit: int) -> bool:
        age = (_to_utc(now) - self.last_heartbeat_at).total_seconds()
        return age > interval_s * miss_limit


class LeaseRegistry:
    """Simulation-only lease table for contract tests — not a security boundary."""

    def __init__(
        self,
        heartbeat_interval_s: float = DEFAULT_HEARTBEAT_INTERVAL_S,
        miss_limit: int = DEFAULT_HEARTBEAT_MISS_LIMIT,
    ) -> None:
        self.heartbeat_interval_s = heartbeat_interval_s
        self.miss_limit = miss_limit
        self._leases: dict[str, LeaseRecord] = {}

    def grant(self, token: str, expires_at: datetime, scopes: set[LeaseScope], now: datetime) -> None:
        self._leases[token] = LeaseRecord(token, expires_at, frozenset(scopes), now)

    def revoke_all(self) -> None:
        self._leases.clear()

    def heartbeat(self, token: str, now: datetime) -> bool:
        rec = self._leases.get(token)
        if rec is None or rec.is_expired(now):
            return False
        rec.last_heartbeat_at = _to_utc(now)
        return True

    def validate(self, token: str, scope: LeaseScope, now: datetime) -> bool:
        rec = self._leases.get(token)
        if rec is None:
            return False
        if rec.is_expired(now) or rec.missed_heartbeats(now, self.heartbeat_interval_s, self.miss_limit):
            return False
        return scope in rec.scopes


def screen_tx_request(
    request: TxRequest,
    now: datetime,
    ledger: IdempotencyLedger,
    replay: ReplayGuard,
    leases: LeaseRegistry,
) -> tuple[TxStatus, Optional[StructuredError]]:
    """Rules every hub applies before forwarding PTT intent to a site (simulation)."""
    if not replay.check_and_record(request.wire_nonce, now):
        return TxStatus.DENIED, StructuredError(
            code="tx.replay_rejected",
            message="wire_nonce was already used.",
            retryable=False,
        )
    if request.is_expired(now):
        return TxStatus.EXPIRED, StructuredError(
            code="tx.expired",
            message="The TX deadline passed before the hub could act.",
        )
    if not leases.validate(request.lease_token, LeaseScope.PTT_REQUEST, now):
        return TxStatus.DENIED, StructuredError(
            code="lease.invalid",
            message="Lease is missing, expired, or lacks ptt.request scope.",
            retryable=True,
            retry_after_s=5.0,
        )
    if not ledger.record(request.idempotency_key, request.deadline, now):
        return TxStatus.DUPLICATE, None
    return TxStatus.GRANTED, None


def is_protocol_compatible(client: ProtocolVersion, hub: ProtocolVersion) -> bool:
    """Major must match; client minor must not exceed hub."""
    return client.major == hub.major and client.minor <= hub.minor