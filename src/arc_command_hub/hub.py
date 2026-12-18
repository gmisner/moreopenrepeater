"""Signaling termination and lease state machine for ARC Command Hub (#543)."""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from contracts import Freshness, Header, Source, StructuredError, new_id, utc_now
from contracts.arc_command_client import (
    ACTIVE_TX_LEASE_RENEWAL_S,
    ARC_COMMAND_SCHEMA_VERSION,
    ActiveTxLeaseRegistry,
    ChannelFreshnessPolicy,
    ChannelState,
    ClientAuthMethod,
    ClientCodec,
    ClientHello,
    ClientPresence,
    DirectorySnapshot,
    DirectorySubscribe,
    HubAuthPolicy,
    HubWelcome,
    LeaseRegistry,
    LeaseScope,
    MediaTransport,
    ProtocolVersion,
    ReplayGuard,
    SESSION_LEASE_WALL_S,
    SessionHeartbeat,
    SessionLeaseDenied,
    SessionLeaseGrant,
    SitePresenceBatch,
    SitePresenceRow,
    TxDecision,
    TxLeaseRenew,
    TxRelease,
    TxRequest,
    TxStatus,
    client_auth_method_allowed,
    is_protocol_compatible,
    negotiate_media,
    parse_arc_command_message,
    screen_tx_request,
)
from contracts.transmit import IdempotencyLedger

from .auth import AuthenticatedPrincipal, HubAuthState, principal_allows_ptt_on_channel
from .directory_catalog import (
    aggregate_channel_states,
    channel_row_state,
    filter_directory_for_principal,
    lab_channel_catalog,
    site_visible_for_principal,
)
from .mock_sites import MockSiteDirectory

HUB_VERSION = "0.0.1-scaffold"
HUB_MODULE_SOURCE = "arc-command-hub"


def _lease_token() -> str:
    return secrets.token_urlsafe(24)[:48]


@dataclass
class CommandHub:
    """In-process Hub: parses contract messages, emits replies (simulation only)."""

    hub_id: str
    sites: MockSiteDirectory
    freshness_policy: ChannelFreshnessPolicy = field(default_factory=ChannelFreshnessPolicy)
    oidc_issuer: str | None = None
    local_auth_enabled: bool = True
    hub_audience: str | None = None
    auth_state: HubAuthState = field(default_factory=HubAuthState)
    hub_protocol: ProtocolVersion = field(default_factory=lambda: ProtocolVersion(major=0, minor=1))
    preferred_codecs: list[ClientCodec] = field(
        default_factory=lambda: [ClientCodec.OPUS_WB, ClientCodec.OPUS_NB]
    )
    _now: Callable[[], datetime] = field(default_factory=utc_now)
    _monotonic: Callable[[], float] = field(default=lambda: 0.0)
    _boot_id: str = field(default_factory=new_id)
    _seq: int = field(default=0, init=False)
    _session_affinity_id: str | None = field(default=None, init=False)
    _session_boot_id: str | None = field(default=None, init=False)
    _lease_token: str | None = field(default=None, init=False)
    _leases: LeaseRegistry = field(default_factory=LeaseRegistry, init=False)
    _replay: ReplayGuard = field(default_factory=ReplayGuard, init=False)
    _idempotency: IdempotencyLedger = field(default_factory=IdempotencyLedger, init=False)
    _tx_leases: ActiveTxLeaseRegistry = field(default_factory=ActiveTxLeaseRegistry, init=False)
    _admitted: AuthenticatedPrincipal | None = field(default=None, init=False)
    _require_admission: bool = field(default=True, init=False)
    _client_presence: ClientPresence | None = field(default=None, init=False)

    def admit_principal(self, principal: AuthenticatedPrincipal) -> None:
        """Bind verified JWT principal before `client.hello` (WSS Bearer path)."""
        self._admitted = principal

    def clear_admission(self) -> None:
        """Logout / WSS close — revoke leases and drop admission."""
        self._leases.revoke_all()
        self._tx_leases = ActiveTxLeaseRegistry()
        self._admitted = None
        self._lease_token = None
        self._client_presence = None

    def revoke_operator(self, issuer: str, subject: str) -> None:
        self.auth_state.revoke_principal(issuer, subject)
        if self._admitted and self._admitted.principal_id == (issuer, subject):
            self.clear_admission()

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _header(self, *, request_id: str | None = None) -> Header:
        return Header(
            schema_version=ARC_COMMAND_SCHEMA_VERSION,
            message_id=new_id(),
            emitted_at=self._now(),
            boot_id=self._boot_id,
            seq=self._next_seq(),
            source=Source(module=HUB_MODULE_SOURCE, version=HUB_VERSION),
            request_id=request_id,
        )

    def _auth_policy(self) -> HubAuthPolicy:
        return HubAuthPolicy(
            allowed_methods=[ClientAuthMethod.OIDC_AUTH_CODE_PKCE],
            oidc_issuer=self.oidc_issuer,
            local_auth_enabled=self.local_auth_enabled,
            dashboard_token_permitted=False,
        )

    def _request_id_from_payload(self, payload: dict[str, Any]) -> str | None:
        if isinstance(payload.get("header"), dict):
            raw_id = payload["header"].get("message_id")
            if isinstance(raw_id, str):
                return raw_id
        return None

    def _admission_guard(self, payload: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Keep auth enforcement on for every inbound frame (ADR 0019 / #591)."""
        principal = self._admitted
        if principal is None:
            denied = SessionLeaseDenied(
                header=self._header(request_id=self._request_id_from_payload(payload)),
                error=StructuredError(
                    code="auth.admission_required",
                    message="Authenticate with Bearer access token before signaling.",
                    retryable=False,
                ),
            )
            return [denied.model_dump(mode="json")]
        now = self._now()
        if principal.expires_at <= now:
            denied = SessionLeaseDenied(
                header=self._header(request_id=self._request_id_from_payload(payload)),
                error=StructuredError(
                    code="auth.token_expired",
                    message="Access token expired.",
                    retryable=True,
                ),
            )
            return [denied.model_dump(mode="json")]
        if self.auth_state.is_revoked(principal):
            denied = SessionLeaseDenied(
                header=self._header(request_id=self._request_id_from_payload(payload)),
                error=StructuredError(
                    code="auth.revoked",
                    message="Operator credentials revoked.",
                    retryable=False,
                ),
            )
            return [denied.model_dump(mode="json")]
        return None

    def terminate(self, payload: dict[str, Any], *, require_admission: bool | None = None) -> list[dict[str, Any]]:
        """Parse, validate, and handle one inbound client message."""
        need_auth = self._require_admission if require_admission is None else require_admission
        if need_auth:
            guarded = self._admission_guard(payload)
            if guarded is not None:
                return guarded
        msg = parse_arc_command_message(payload)
        if isinstance(msg, ClientHello):
            return [out.model_dump(mode="json") for out in self._handle_hello(msg)]
        if isinstance(msg, SessionHeartbeat):
            self._handle_heartbeat(msg)
            return []
        if isinstance(msg, TxRequest):
            decision = self._handle_tx_request(msg)
            return [decision.model_dump(mode="json")]
        if isinstance(msg, TxLeaseRenew):
            self._handle_tx_renew(msg)
            return []
        if isinstance(msg, TxRelease):
            self._handle_tx_release(msg)
            return []
        if isinstance(msg, DirectorySubscribe):
            snap = self._handle_directory_subscribe(msg)
            return [snap.model_dump(mode="json")]
        if isinstance(msg, ClientPresence):
            batch = self._handle_client_presence(msg)
            return [batch.model_dump(mode="json")]
        raise ValueError(f"unsupported inbound kind for hub scaffold: {msg.kind}")

    def _handle_hello(self, hello: ClientHello) -> list[HubWelcome | SessionLeaseGrant | SessionLeaseDenied]:
        principal = self._admitted
        if principal is None:
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="auth.admission_required",
                        message="Bearer admission missing.",
                        retryable=False,
                    ),
                )
            ]
        now = self._now()
        if principal.expires_at <= now:
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="auth.token_expired",
                        message="Access token expired.",
                        retryable=True,
                    ),
                )
            ]
        if self.auth_state.is_revoked(principal):
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="auth.revoked",
                        message="Operator credentials revoked.",
                        retryable=False,
                    ),
                )
            ]

        if hello.selected_hub_id != self.hub_id:
            denied = SessionLeaseDenied(
                header=self._header(request_id=hello.header.message_id),
                error=StructuredError(
                    code="hub.selected_mismatch",
                    message="Client selected a different hub; break-before-make when switching hubs.",
                    retryable=True,
                ),
            )
            return [denied]
        if hello.media_transport is MediaTransport.QUIC_RESERVED:
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="media.transport_rejected",
                        message="quic.reserved is not negotiated in protocol v0.1.",
                        retryable=False,
                    ),
                )
            ]
        if not client_auth_method_allowed(hello.auth_method.value):
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="auth.method_forbidden",
                        message="Auth method is not permitted on this hub.",
                        retryable=False,
                    ),
                )
            ]
        if not is_protocol_compatible(hello.protocol, self.hub_protocol):
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="protocol.incompatible",
                        message="Client protocol is newer than this hub supports.",
                        retryable=False,
                    ),
                )
            ]

        affinity_hint = hello.session_affinity_hint
        reconnect = (
            affinity_hint is not None
            and self._session_affinity_id is not None
            and affinity_hint == self._session_affinity_id
        )
        if hello.session_boot_id != self._session_boot_id and not reconnect:
            self._leases.revoke_all()
            self._tx_leases = ActiveTxLeaseRegistry()
            self._session_affinity_id = new_id()

        if self._session_affinity_id is None:
            self._session_affinity_id = new_id()
        self._session_boot_id = hello.session_boot_id

        if reconnect:
            self._tx_leases = ActiveTxLeaseRegistry()

        try:
            profile = negotiate_media(hello.media_offer, self.preferred_codecs)
        except ValueError:
            return [
                SessionLeaseDenied(
                    header=self._header(request_id=hello.header.message_id),
                    error=StructuredError(
                        code="media.no_codec_overlap",
                        message="No overlapping Opus codec with hub preferences.",
                        retryable=False,
                    ),
                )
            ]

        welcome = HubWelcome(
            header=self._header(request_id=hello.header.message_id),
            hub_id=self.hub_id,
            protocol=self.hub_protocol,
            media_profile=profile,
            auth_policy=self._auth_policy(),
            freshness_policy=self.freshness_policy,
            session_affinity_id=self._session_affinity_id,
            sites=list(self.sites.site_ids),
            capabilities=["directory.v1", "multi.monitor", "ptt.request", "webrtc.media.stub"],
        )
        lease_scopes = set(principal.scopes)
        token = _lease_token()
        self._lease_token = token
        wall_expires = now + timedelta(seconds=SESSION_LEASE_WALL_S)
        lease_expires = min(wall_expires, principal.expires_at)
        self._leases.grant(token, lease_expires, lease_scopes, now)
        grant = SessionLeaseGrant(
            header=self._header(request_id=hello.header.message_id),
            lease_token=token,
            expires_at=lease_expires,
            scopes=sorted(lease_scopes, key=lambda s: s.value),
        )
        return [welcome, grant]

    def _handle_heartbeat(self, beat: SessionHeartbeat) -> None:
        self._leases.heartbeat(beat.lease_token, self._now())

    def _directory_catalog_rows(self) -> list:
        now = self._now()
        return lab_channel_catalog(site_ids=self.sites.site_ids, hub_id=self.hub_id, now=now)

    def _handle_directory_subscribe(self, sub: DirectorySubscribe) -> DirectorySnapshot:
        principal = self._admitted
        if principal is None:
            raise ValueError("directory.subscribe requires admission")
        if LeaseScope.DIRECTORY_READ not in principal.scopes:
            raise ValueError("directory.read scope required")
        token = self._lease_token
        if token is None or not self._leases.validate(token, LeaseScope.DIRECTORY_READ, self._now()):
            raise ValueError("active session lease with directory.read required")
        rows = filter_directory_for_principal(self._directory_catalog_rows(), principal)
        if sub.channel_ids:
            wanted = set(sub.channel_ids)
            rows = [r for r in rows if r.channel_id in wanted]
        if not sub.include_offline:
            rows = [
                r
                for r in rows
                if channel_row_state(r.channel_id, self.sites, self._monotonic()) is not ChannelState.OFFLINE
            ]
        updated: list = []
        for ref in rows:
            state = channel_row_state(ref.channel_id, self.sites, self._monotonic())
            updated.append(ref.model_copy(update={"state": state, "last_seen_at": self._now()}))
        return DirectorySnapshot(
            header=self._header(request_id=sub.header.message_id),
            channels=updated,
            generated_at=self._now(),
            freshness_policy=self.freshness_policy,
        )

    def _handle_client_presence(self, presence: ClientPresence) -> SitePresenceBatch:
        """Terminate handset monitor selection; emit scoped site presence (lab mock sites only)."""
        principal = self._admitted
        if principal is None:
            raise ValueError("presence.client requires admission")
        if LeaseScope.MONITOR not in principal.scopes:
            raise ValueError("monitor scope required")
        token = self._lease_token
        if token is None or not self._leases.validate(token, LeaseScope.MONITOR, self._now()):
            raise ValueError("active session lease with monitor scope required")
        visible_channels = {
            ref.channel_id
            for ref in filter_directory_for_principal(self._directory_catalog_rows(), principal)
        }
        monitoring = [cid for cid in presence.monitoring_channel_ids if cid in visible_channels]
        self._client_presence = presence.model_copy(update={"monitoring_channel_ids": monitoring})
        now = self._now()
        rows: list[SitePresenceRow] = []
        freshness = Freshness(observed_at=now, max_age_s=self.freshness_policy.stale_after_s)
        catalog = filter_directory_for_principal(self._directory_catalog_rows(), principal)
        states_by_site: dict[str, list[ChannelState]] = {}
        for ref in catalog:
            if not ref.site_id.startswith("site_"):
                continue
            if not site_visible_for_principal(principal, ref.site_id):
                continue
            state = channel_row_state(ref.channel_id, self.sites, self._monotonic())
            states_by_site.setdefault(ref.site_id, []).append(state)
        for site_id in self.sites.site_ids:
            if not site_visible_for_principal(principal, site_id):
                continue
            channel_states = states_by_site.get(site_id)
            if not channel_states:
                channel_states = [
                    self.sites.channel_state(f"{site_id}.main", self._monotonic()),
                ]
            rows.append(
                SitePresenceRow(
                    site_id=site_id,
                    state=aggregate_channel_states(channel_states),
                    last_seen_at=now,
                    freshness=freshness,
                    active_speaker=None,
                )
            )
        rows.sort(key=lambda r: r.site_id)
        return SitePresenceBatch(
            header=self._header(request_id=presence.header.message_id),
            rows=rows,
        )

    def client_presence_snapshot(self) -> ClientPresence | None:
        """Latest terminated client presence for this connection (lab introspection)."""
        return self._client_presence

    def _handle_tx_request(self, request: TxRequest) -> TxDecision:
        header = self._header(request_id=request.header.message_id)
        principal = self._admitted
        if principal is not None and not principal_allows_ptt_on_channel(principal, request.channel_id):
            return TxDecision(
                header=header,
                status=TxStatus.DENIED,
                error=StructuredError(
                    code="auth.site_scope_denied",
                    message="Operator lacks PTT scope for this site/channel.",
                    retryable=False,
                ),
            )
        channel_state = self.sites.channel_state(request.channel_id, self._monotonic())
        status, err = screen_tx_request(
            request,
            self._now(),
            self._idempotency,
            self._replay,
            self._leases,
            channel_state=channel_state,
        )
        if status is TxStatus.GRANTED:
            grant_id = new_id()
            expires = self._tx_leases.issue(grant_id, self._now())
            return TxDecision(
                header=header,
                status=TxStatus.GRANTED,
                grant_id=grant_id,
                tx_lease_expires_at=expires,
                tx_lease_renewal_s=ACTIVE_TX_LEASE_RENEWAL_S,
            )
        return TxDecision(header=header, status=status, error=err)

    def _handle_tx_renew(self, renew: TxLeaseRenew) -> None:
        if not self._leases.validate(renew.lease_token, LeaseScope.PTT_REQUEST, self._now()):
            return
        self._replay.check_and_record(renew.wire_nonce, self._now())
        self._tx_leases.renew(renew.grant_id, self._now())

    def _handle_tx_release(self, release: TxRelease) -> None:
        if not self._leases.validate(release.lease_token, LeaseScope.PTT_REQUEST, self._now()):
            return
        self._replay.check_and_record(release.wire_nonce, self._now())
        self._tx_leases.release(release.grant_id)

    def tx_grant_valid(self, grant_id: str, at: datetime | None = None) -> bool:
        return self._tx_leases.is_valid(grant_id, at or self._now())

    def session_lease_valid(self, token: str | None = None, at: datetime | None = None) -> bool:
        tok = token or self._lease_token
        if tok is None:
            return False
        return self._leases.validate(tok, LeaseScope.PTT_REQUEST, at or self._now())