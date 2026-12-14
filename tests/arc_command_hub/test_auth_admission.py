"""ARC Command Hub auth admission matrix (#525 / ADR 0019)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from arc_command_hub.admission import AdmissionRegistry, WSSAdmissionGate
from arc_command_hub.auth import HubAuthState, LabJWTVerifier, admit_bearer, redact_bearer_for_log
from arc_command_hub.hub import CommandHub
from arc_command_hub.mock_sites import MockSiteDirectory
from contracts.arc_command_client import (
    HubWelcome,
    LeaseScope,
    SessionLeaseDenied,
    SessionLeaseGrant,
    TxDecision,
    TxStatus,
)
from arc_command_hub.lab_tokens import (
    LAB_AUDIENCE,
    LAB_ISSUER,
    lab_jwks,
    mint_access_token,
    mint_id_token_shaped,
)

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _verifier() -> LabJWTVerifier:
    return LabJWTVerifier(hub_audience=LAB_AUDIENCE, issuer=LAB_ISSUER, jwks_json=lab_jwks())


def _hub(clock_now: datetime = NOW) -> CommandHub:
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    sites.touch_all(0.0)
    hub = CommandHub(
        hub_id="hub_dispatch_1",
        sites=sites,
        oidc_issuer=LAB_ISSUER,
        hub_audience=LAB_AUDIENCE,
        _now=lambda: clock_now,
        _monotonic=lambda: 0.0,
    )
    return hub


def _full_scopes_token(now: datetime = NOW) -> str:
    return mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175", "site_1999"],
        now=now,
    )


def _admit(hub: CommandHub, token: str, now: datetime = NOW) -> None:
    principal, err = admit_bearer(token, verifier=_verifier(), auth_state=hub.auth_state, now=now)
    assert err is None
    assert principal is not None
    hub.admit_principal(principal)


def test_admission_rejects_missing_bearer():
    principal, err = admit_bearer(None, verifier=_verifier(), auth_state=HubAuthState(), now=NOW)
    assert principal is None
    assert err is not None
    assert err.code == "auth.missing_bearer"


def test_admission_rejects_expired_token():
    token = mint_access_token(
        scopes=["monitor"],
        sites=[],
        now=NOW - timedelta(minutes=10),
        ttl_s=60,
    )
    _, err = admit_bearer(token, verifier=_verifier(), auth_state=HubAuthState(), now=NOW)
    assert err is not None
    assert err.code == "auth.token_expired"


def test_admission_rejects_wrong_audience():
    token = mint_access_token(scopes=["monitor"], sites=None, now=NOW, audience="hub://other")
    _, err = admit_bearer(token, verifier=_verifier(), auth_state=HubAuthState(), now=NOW)
    assert err is not None
    assert err.code == "auth.token_rejected"


def test_admission_rejects_id_token_shaped():
    token = mint_id_token_shaped(now=NOW)
    _, err = admit_bearer(token, verifier=_verifier(), auth_state=HubAuthState(), now=NOW)
    assert err is not None


def test_hello_without_admission_denied():
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=lambda: NOW, _monotonic=lambda: 0.0)
    out = hub.terminate(_load("arc_command_client_hello.json"))
    assert len(out) == 1
    denied = SessionLeaseDenied.model_validate(out[0])
    assert denied.error.code == "auth.admission_required"


def test_hello_grants_least_privilege_scopes_only():
    hub = _hub()
    token = mint_access_token(
        scopes=["monitor", "directory.read"],
        sites=None,
        now=NOW,
    )
    _admit(hub, token)
    out = hub.terminate(_load("arc_command_client_hello.json"))
    grant = SessionLeaseGrant.model_validate(out[1])
    assert LeaseScope.PTT_REQUEST not in grant.scopes
    assert LeaseScope.MONITOR in grant.scopes


def test_site_scope_denies_ptt_on_other_site():
    hub = _hub()
    token = mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_1999"],
        now=NOW,
    )
    _admit(hub, token)
    hello_out = hub.terminate(_load("arc_command_client_hello.json"))
    grant = SessionLeaseGrant.model_validate(hello_out[1])
    tx_payload = _load("arc_command_tx_request.json")
    tx_payload["lease_token"] = grant.lease_token
    tx_payload["channel_id"] = "site_27175.main"
    decision = TxDecision.model_validate(hub.terminate(tx_payload)[0])
    assert decision.status is TxStatus.DENIED
    assert decision.error is not None
    assert decision.error.code == "auth.site_scope_denied"


def test_two_session_isolation_separate_hubs():
    auth_state = HubAuthState()
    gate = WSSAdmissionGate(verifier=_verifier(), auth_state=auth_state, registry=AdmissionRegistry())
    token_a = mint_access_token(subject="op_a", scopes=["monitor"], sites=None, now=NOW)
    token_b = mint_access_token(subject="op_b", scopes=["monitor"], sites=None, now=NOW)
    p_a, err_a = gate.admit_connection(f"Bearer {token_a}", session_id="sess-a", now=NOW)
    p_b, err_b = gate.admit_connection(f"Bearer {token_b}", session_id="sess-b", now=NOW)
    assert err_a is None and err_b is None
    assert p_a is not None and p_b is not None
    assert p_a.subject != p_b.subject
    assert len(gate.registry.sessions) == 2

    gate.disconnect("sess-a")
    assert "sess-a" not in gate.registry.sessions
    assert "sess-b" in gate.registry.sessions


def test_redaction_never_logs_raw_bearer():
    token = _full_scopes_token()
    logged = redact_bearer_for_log(f"Bearer {token}")
    assert token not in logged
    assert "Bearer [redacted]" == logged


def test_revoke_closes_admitted_session():
    hub = _hub()
    token = _full_scopes_token()
    _admit(hub, token)
    hub.terminate(_load("arc_command_client_hello.json"))
    hub.revoke_operator(LAB_ISSUER, "operator_gear")
    denied = SessionLeaseDenied.model_validate(hub.terminate(_load("arc_command_client_hello.json"))[0])
    assert denied.error.code == "auth.admission_required"


def test_wss_idle_revoke_after_principal_revocation():
    hub = _hub()
    token = _full_scopes_token()
    _admit(hub, token)
    hub.terminate(_load("arc_command_client_hello.json"))
    hub.auth_state.revoke_principal(LAB_ISSUER, "operator_gear")
    denied = SessionLeaseDenied.model_validate(hub.terminate(_load("arc_command_client_hello.json"))[0])
    assert denied.error.code == "auth.revoked"


def test_session_lease_capped_by_token_expiry():
    clock = NOW
    hub = _hub(clock)
    short = mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175"],
        now=clock,
        ttl_s=30,
    )
    _admit(hub, short, now=clock)
    out = hub.terminate(_load("arc_command_client_hello.json"))
    grant = SessionLeaseGrant.model_validate(out[1])
    assert grant.expires_at <= clock + timedelta(seconds=30)