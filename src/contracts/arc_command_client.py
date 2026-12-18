"""ARC Command handset ↔ Command Hub contracts (ADR 0017, issue #523).

**Draft only.** Nothing in production imports this module yet. Handsets do not
speak Arc `ARC1` site-to-site wire in v1; the hub bridges to per-site management
and core-mediated PTT using existing Arc/API boundaries where applicable.

Normative transport/auth/freshness defaults reflect maintainer freeze (PR #545).
See docs/contracts/arc-command-client.md.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Annotated, Any, ClassVar, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .common import (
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
#: Negotiated product protocol `major.minor` (draft 0.x; decisions frozen in v0.1).
CLIENT_PROTOCOL_MAJOR = 0
CLIENT_PROTOCOL_MINOR = 1

OPERATOR_REF_PATTERN = r"^[A-Za-z0-9._:@-]{1,128}$"
SITE_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"
CHANNEL_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"
HUB_REF_PATTERN = r"^[A-Za-z0-9._:-]{1,64}$"
SPEAKER_REF_PATTERN = r"^speaker:[A-Za-z0-9._:-]{8,128}$"

LEASE_TOKEN_PATTERN = r"^[A-Za-z0-9_-]{16,128}$"
NONCE_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"

# Session operator lease (hub ↔ client)
SESSION_LEASE_WALL_S = 300.0
DEFAULT_HEARTBEAT_INTERVAL_S = 2.0
DEFAULT_HEARTBEAT_MISS_LIMIT = 2

# Core-enforced active TX lease (site path). TTL applies on issue and each renew.
ACTIVE_TX_LEASE_INITIAL_S = 1.0
ACTIVE_TX_LEASE_TTL_S = ACTIVE_TX_LEASE_INITIAL_S
# Client→hub send cadence for ``tx.lease.renew`` (not the renewed expiry window).
ACTIVE_TX_LEASE_RENEWAL_S = 0.25

# Channel / site freshness defaults (~2s site update cadence)
DEFAULT_STALE_AFTER_S = 5.0
DEFAULT_OFFLINE_AFTER_S = 15.0

# Aliases for older references in tests
MAX_LEASE_WALL_S = SESSION_LEASE_WALL_S


class SignalingTransport(str, Enum):
    """Versioned ARC Command control plane."""

    WSS = "wss"


class MediaTransport(str, Enum):
    """Real-time media plane."""

    WEBRTC_RTP_SRTP_OPUS = "webrtc.rtp.srtp.opus"
    QUIC_RESERVED = "quic.reserved"  # not selected for v1; evaluation only


class DiscoveryTransport(str, Enum):
    HTTPS = "https"


class ClientAuthMethod(str, Enum):
    """Handset→hub auth: OIDC authorization-code + PKCE S256 (native).

    Self-hosted and external IdPs use this same method; ``HubAuthPolicy.local_auth_enabled``
    and ``oidc_issuer`` describe deployment only. Privileged dashboard tokens are excluded.
    """

    OIDC_AUTH_CODE_PKCE = "oidc.authorization_code.pkce"


FORBIDDEN_CLIENT_AUTH_METHODS = frozenset(
    {
        "dashboard.token",
        "dashboard.session",
        "api.dashboard_bearer",
        "dashboard.bearer",
    }
)


class ClientCodec(str, Enum):
    OPUS_NB = "opus_nb"
    OPUS_WB = "opus_wb"
    LPCM16_8K = "lpcm16_8k"
    LPCM16_16K = "lpcm16_16k"


class ChannelState(str, Enum):
    UNKNOWN = "unknown"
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


class SpeakerSourceType(str, Enum):
    LOCAL_RF = "local.rf"
    ARC_LINK = "arc.link"
    REMOTE_COMMAND = "remote.command"


class SpeakerVerificationLevel(str, Enum):
    UNVERIFIED = "unverified"
    OPERATOR_ASSERTED = "operator.asserted"
    SITE_ATTESTED = "site.attested"


class ProtocolVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    major: int = Field(ge=0, le=255)
    minor: int = Field(ge=0, le=255)


class ChannelFreshnessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stale_after_s: float = Field(default=DEFAULT_STALE_AFTER_S, gt=0)
    offline_after_s: float = Field(default=DEFAULT_OFFLINE_AFTER_S, gt=0)

    @model_validator(mode="after")
    def _offline_after_stale(self) -> "ChannelFreshnessPolicy":
        if self.offline_after_s < self.stale_after_s:
            raise ValueError("offline_after_s must be >= stale_after_s")
        return self


class HubAuthPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed_methods: list[ClientAuthMethod] = Field(min_length=1, max_length=8)
    oidc_issuer: Optional[str] = Field(default=None, max_length=256)
    local_auth_enabled: bool = False
    dashboard_token_permitted: Literal[False] = False


HUB_DISCOVERY_WELL_KNOWN_PATH = "/.well-known/arc-command-hub.json"


class HubDiscoveryDocument(BaseModel):
    """Read-only HTTPS discovery metadata (ADR 0018/0019; #603).

    Nonsensitive fields only — no JWKS paths, secrets, or IdP emulation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    hub_id: str = Field(pattern=HUB_REF_PATTERN)
    signaling_url: str = Field(max_length=512)
    oidc_issuer: str = Field(max_length=256)
    resource_audience: str = Field(max_length=256)
    auth_policy: HubAuthPolicy
    watch_read_snapshot_path: Optional[str] = Field(default=None, max_length=256)


class MediaProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    codec: ClientCodec
    frame_ms: int = Field(default=20, ge=5, le=60)
    sample_rate_hz: int = Field(default=8000, ge=8000, le=48000)
    media_transport: MediaTransport = MediaTransport.WEBRTC_RTP_SRTP_OPUS


class MediaOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    codecs: list[ClientCodec] = Field(min_length=1, max_length=8)
    frame_ms: int = Field(default=20, ge=5, le=60)
    media_transport: MediaTransport = MediaTransport.WEBRTC_RTP_SRTP_OPUS


class SpeakerVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    level: SpeakerVerificationLevel = SpeakerVerificationLevel.UNVERIFIED
    verified_at: Optional[UtcDatetime] = None


class SpeakerIdentity(BaseModel):
    """Opaque `speaker_ref` for logs/events; human fields separate for UI."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    speaker_ref: str = Field(pattern=SPEAKER_REF_PATTERN)
    callsign: Optional[str] = Field(default=None, max_length=32)
    display_name: Optional[str] = Field(default=None, max_length=64)
    source_site_id: str = Field(pattern=SITE_REF_PATTERN)
    source_type: SpeakerSourceType
    verification: SpeakerVerification = Field(default_factory=SpeakerVerification)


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
    last_seen_at: Optional[UtcDatetime] = None


class ClientHello(Message):
    """First control message after HTTPS discovery and OIDC/local auth setup."""

    SCHEMA_VERSION: ClassVar[int] = ARC_COMMAND_SCHEMA_VERSION
    kind: Literal["client.hello"] = "client.hello"
    client_install_id: str = Field(pattern=ID_PATTERN)
    device_model: str = Field(max_length=80)
    protocol: ProtocolVersion
    selected_hub_id: str = Field(pattern=HUB_REF_PATTERN)
    signaling_transport: SignalingTransport = SignalingTransport.WSS
    media_transport: MediaTransport = MediaTransport.WEBRTC_RTP_SRTP_OPUS
    auth_method: ClientAuthMethod
    media_offer: MediaOffer
    operator_ref: Optional[str] = Field(default=None, pattern=OPERATOR_REF_PATTERN)
    session_boot_id: str = Field(pattern=ID_PATTERN)
    #: v1: one active hub session per client; affinity token for reconnect.
    session_affinity_hint: Optional[str] = Field(default=None, pattern=ID_PATTERN)


class HubWelcome(Message):
    kind: Literal["hub.welcome"] = "hub.welcome"
    hub_id: str = Field(pattern=HUB_REF_PATTERN)
    protocol: ProtocolVersion
    signaling_transport: SignalingTransport = SignalingTransport.WSS
    media_transport: MediaTransport = MediaTransport.WEBRTC_RTP_SRTP_OPUS
    media_profile: MediaProfile
    auth_policy: HubAuthPolicy
    freshness_policy: ChannelFreshnessPolicy = Field(default_factory=ChannelFreshnessPolicy)
    session_lease_wall_s: float = Field(default=SESSION_LEASE_WALL_S, gt=0, le=SESSION_LEASE_WALL_S)
    heartbeat_interval_s: float = Field(default=DEFAULT_HEARTBEAT_INTERVAL_S, gt=0, le=60)
    tx_lease_initial_s: float = Field(default=ACTIVE_TX_LEASE_INITIAL_S, gt=0, le=30)
    #: Recommended client ``tx.lease.renew`` cadence; each valid renew extends TTL by ``tx_lease_initial_s``.
    tx_lease_renewal_s: float = Field(default=ACTIVE_TX_LEASE_RENEWAL_S, gt=0, le=5)
    session_affinity_id: str = Field(pattern=ID_PATTERN)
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
    freshness_policy: ChannelFreshnessPolicy = Field(default_factory=ChannelFreshnessPolicy)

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
    active_speaker: Optional[SpeakerIdentity] = None


class SitePresenceBatch(Message):
    kind: Literal["presence.sites"] = "presence.sites"
    rows: list[SitePresenceRow] = Field(max_length=64)


class SessionLeaseGrant(Message):
    kind: Literal["lease.granted"] = "lease.granted"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    expires_at: UtcDatetime
    scopes: list[LeaseScope] = Field(min_length=1, max_length=8)
    renewable: bool = True
    heartbeat_interval_s: float = Field(default=DEFAULT_HEARTBEAT_INTERVAL_S, gt=0, le=60)
    session_lease_wall_s: float = Field(default=SESSION_LEASE_WALL_S, gt=0, le=SESSION_LEASE_WALL_S)

    @model_validator(mode="after")
    def _lease_window(self) -> "SessionLeaseGrant":
        lifetime = self.expires_at - self.header.emitted_at
        if lifetime <= timedelta(0):
            raise ValueError("expires_at must be after emitted_at")
        if lifetime > timedelta(seconds=self.session_lease_wall_s):
            raise ValueError(f"lease exceeds session_lease_wall_s ({self.session_lease_wall_s}s)")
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
    tx_lease_expires_at: Optional[UtcDatetime] = None
    #: Recommended renew send interval (``ACTIVE_TX_LEASE_RENEWAL_S``); expiry extension uses TTL, not this value.
    tx_lease_renewal_s: Optional[float] = Field(default=None, gt=0, le=5)
    error: Optional[StructuredError] = None

    @model_validator(mode="after")
    def _fields_match_status(self) -> "TxDecision":
        if self.header.request_id is None:
            raise ValueError("tx.decision must set header.request_id")
        if self.status is TxStatus.GRANTED:
            if self.grant_id is None:
                raise ValueError("granted decision needs grant_id")
            if self.tx_lease_expires_at is None or self.tx_lease_renewal_s is None:
                raise ValueError("granted decision needs active TX lease fields")
        if self.status is TxStatus.DENIED and self.error is None:
            raise ValueError("denied decision needs error")
        return self


class TxLeaseRenew(Message):
    kind: Literal["tx.lease.renew"] = "tx.lease.renew"
    lease_token: str = Field(pattern=LEASE_TOKEN_PATTERN)
    grant_id: str = Field(pattern=ID_PATTERN)
    wire_nonce: str = Field(pattern=NONCE_PATTERN)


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
        TxLeaseRenew,
        TxRelease,
    ],
    Field(discriminator="kind"),
]

arc_command_adapter: TypeAdapter[Any] = TypeAdapter(ArcCommandMessage)


def parse_arc_command_message(data: dict[str, Any]) -> Any:
    return arc_command_adapter.validate_python(data)


def client_auth_method_allowed(method: str) -> bool:
    """Reject privileged dashboard token bridges."""
    normalized = method.strip().lower()
    if normalized in FORBIDDEN_CLIENT_AUTH_METHODS or normalized.startswith("dashboard."):
        return False
    try:
        ClientAuthMethod(normalized)
    except ValueError:
        return False
    return True


def channel_state_from_last_seen(
    last_seen_at: datetime,
    now: datetime,
    *,
    policy: ChannelFreshnessPolicy | None = None,
    disconnected: bool = False,
) -> ChannelState:
    if disconnected:
        return ChannelState.OFFLINE
    policy = policy or ChannelFreshnessPolicy()
    age = (_to_utc(now) - _to_utc(last_seen_at)).total_seconds()
    if age >= policy.offline_after_s:
        return ChannelState.OFFLINE
    if age >= policy.stale_after_s:
        return ChannelState.STALE
    return ChannelState.ONLINE


def channel_allows_tx_grant(state: ChannelState) -> bool:
    return state in (ChannelState.ONLINE, ChannelState.DEGRADED)


def site_session_age_s(last_update_monotonic_s: float, hub_monotonic_now_s: float) -> float:
    """Age of the latest valid current-site-session update on the hub monotonic clock."""
    if last_update_monotonic_s > hub_monotonic_now_s:
        return 0.0
    return hub_monotonic_now_s - last_update_monotonic_s


def channel_state_from_site_session_age(
    age_s: float,
    *,
    policy: ChannelFreshnessPolicy | None = None,
    disconnected: bool = False,
) -> ChannelState:
    if disconnected:
        return ChannelState.OFFLINE
    policy = policy or ChannelFreshnessPolicy()
    if age_s >= policy.offline_after_s:
        return ChannelState.OFFLINE
    if age_s >= policy.stale_after_s:
        return ChannelState.STALE
    return ChannelState.ONLINE


def negotiate_media(offer: MediaOffer, hub_prefers: list[ClientCodec]) -> MediaProfile:
    for codec in hub_prefers:
        if codec in offer.codecs:
            rate = 16000 if codec in (ClientCodec.OPUS_WB, ClientCodec.LPCM16_16K) else 8000
            return MediaProfile(
                codec=codec,
                frame_ms=offer.frame_ms,
                sample_rate_hz=rate,
                media_transport=offer.media_transport,
            )
    raise ValueError("no_codec_overlap")


class ReplayGuard:
    def __init__(self, max_entries: int = 4096, ttl_s: float = 3600.0) -> None:
        self.max_entries = max_entries
        self.ttl_s = ttl_s
        self._seen_at: dict[str, datetime] = {}

    def _prune(self, now: datetime) -> None:
        cutoff = _to_utc(now) - timedelta(seconds=self.ttl_s)
        for key in [k for k, ts in self._seen_at.items() if ts < cutoff]:
            del self._seen_at[key]

    def check_and_record(self, key: str, now: datetime) -> bool:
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

    def _revoke(self, token: str) -> None:
        self._leases.pop(token, None)

    def heartbeat(self, token: str, now: datetime) -> bool:
        rec = self._leases.get(token)
        if rec is None:
            return False
        if rec.is_expired(now) or rec.missed_heartbeats(now, self.heartbeat_interval_s, self.miss_limit):
            self._revoke(token)
            return False
        rec.last_heartbeat_at = _to_utc(now)
        return True

    def validate(self, token: str, scope: LeaseScope, now: datetime) -> bool:
        rec = self._leases.get(token)
        if rec is None:
            return False
        if rec.is_expired(now) or rec.missed_heartbeats(now, self.heartbeat_interval_s, self.miss_limit):
            self._revoke(token)
            return False
        return scope in rec.scopes


class ActiveTxLeaseRecord:
    __slots__ = ("grant_id", "expires_at")

    def __init__(self, grant_id: str, expires_at: datetime) -> None:
        self.grant_id = grant_id
        self.expires_at = _to_utc(expires_at)


class ActiveTxLeaseRegistry:
    """Simulation of core-enforced short TX lease + renewal."""

    def __init__(
        self,
        ttl_s: float = ACTIVE_TX_LEASE_TTL_S,
        renewal_cadence_s: float = ACTIVE_TX_LEASE_RENEWAL_S,
    ) -> None:
        self.ttl_s = ttl_s
        self.renewal_cadence_s = renewal_cadence_s
        self._grants: dict[str, ActiveTxLeaseRecord] = {}

    def issue(self, grant_id: str, now: datetime) -> datetime:
        expires = _to_utc(now) + timedelta(seconds=self.ttl_s)
        self._grants[grant_id] = ActiveTxLeaseRecord(grant_id, expires)
        return expires

    def renew(self, grant_id: str, now: datetime) -> bool:
        rec = self._grants.get(grant_id)
        if rec is None or _to_utc(now) >= rec.expires_at:
            return False
        rec.expires_at = _to_utc(now) + timedelta(seconds=self.ttl_s)
        return True

    def release(self, grant_id: str) -> None:
        self._grants.pop(grant_id, None)

    def is_valid(self, grant_id: str, now: datetime) -> bool:
        rec = self._grants.get(grant_id)
        return rec is not None and _to_utc(now) < rec.expires_at


def screen_tx_request(
    request: TxRequest,
    now: datetime,
    ledger: IdempotencyLedger,
    replay: ReplayGuard,
    leases: LeaseRegistry,
    *,
    channel_state: ChannelState = ChannelState.UNKNOWN,
) -> tuple[TxStatus, Optional[StructuredError]]:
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
    if not channel_allows_tx_grant(channel_state):
        if channel_state is ChannelState.OFFLINE:
            code = "tx.destination_offline"
        elif channel_state is ChannelState.UNKNOWN:
            code = "tx.destination_unknown"
        else:
            code = "tx.destination_stale"
        return TxStatus.DENIED, StructuredError(
            code=code,
            message="Destination is unknown, stale, or offline; new TX grants are not issued.",
            retryable=channel_state in (ChannelState.STALE, ChannelState.UNKNOWN),
            retry_after_s=DEFAULT_STALE_AFTER_S
            if channel_state in (ChannelState.STALE, ChannelState.UNKNOWN)
            else None,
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
    return client.major == hub.major and client.minor <= hub.minor