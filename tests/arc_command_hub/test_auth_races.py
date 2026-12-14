"""Logout / switch race coverage for lab auth (#525)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from arc_command_hub.auth import admit_bearer
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.auth import LabJWTVerifier
from arc_command_hub.mock_sites import MockSiteDirectory
from contracts.arc_command_client import SessionLeaseDenied

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, 0, tzinfo=timezone.utc)


def _verifier() -> LabJWTVerifier:
    return LabJWTVerifier(hub_audience=LAB_AUDIENCE, issuer=LAB_ISSUER, jwks_json=lab_jwks())


def test_logout_clears_admission_before_second_hello():
    hub = CommandHub(hub_id="hub_dispatch_1", sites=MockSiteDirectory(("site_27175",)), _now=lambda: NOW)
    token = mint_access_token(
        scopes=["monitor"],
        sites=None,
        now=NOW,
    )
    principal, _ = admit_bearer(token, verifier=_verifier(), auth_state=hub.auth_state, now=NOW)
    assert principal
    hub.admit_principal(principal)
    hello = json.loads((FIXTURES / "arc_command_client_hello.json").read_text())
    assert len(hub.terminate(hello)) == 2
    hub.clear_admission()
    denied = SessionLeaseDenied.model_validate(hub.terminate(hello)[0])
    assert denied.error.code == "auth.admission_required"


def test_switch_operator_requires_fresh_bearer():
    hub = CommandHub(hub_id="hub_dispatch_1", sites=MockSiteDirectory(("site_27175",)), _now=lambda: NOW)
    first = mint_access_token(subject="op_a", scopes=["monitor"], sites=None, now=NOW)
    second = mint_access_token(subject="op_b", scopes=["monitor"], sites=None, now=NOW)
    p1, _ = admit_bearer(first, verifier=_verifier(), auth_state=hub.auth_state, now=NOW)
    assert p1
    hub.admit_principal(p1)
    hub.clear_admission()
    p2, _ = admit_bearer(second, verifier=_verifier(), auth_state=hub.auth_state, now=NOW)
    assert p2
    hub.admit_principal(p2)
    assert p2.subject == "op_b"