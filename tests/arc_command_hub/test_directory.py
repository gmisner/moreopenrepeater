"""Directory snapshot + scope filtering for lab Hub (#531)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from arc_command_hub.admission import LabJWTVerifier
from arc_command_hub.auth import admit_bearer
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, lab_jwks, mint_access_token
from arc_command_hub.mock_sites import MockSiteDirectory
from contracts.arc_command_client import DirectorySnapshot, SessionLeaseGrant

FIXTURES = Path(__file__).resolve().parents[1] / "contracts" / "fixtures"
NOW = datetime(2026, 12, 14, 20, 1, tzinfo=timezone.utc)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _verifier() -> LabJWTVerifier:
    return LabJWTVerifier(hub_audience=LAB_AUDIENCE, issuer=LAB_ISSUER, jwks_json=lab_jwks())


def _admit(hub: CommandHub, token: str) -> None:
    principal, err = admit_bearer(token, verifier=_verifier(), auth_state=hub.auth_state, now=NOW)
    assert err is None and principal is not None
    hub.admit_principal(principal)


def test_directory_snapshot_respects_site_scope():
    sites = MockSiteDirectory(("site_27175", "site_1999"))
    sites.touch_all(10.0)
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=lambda: NOW, _monotonic=lambda: 10.0)
    token = mint_access_token(
        scopes=["monitor", "directory.read", "ptt.request"],
        sites=["site_27175"],
        now=NOW,
    )
    _admit(hub, token)
    hello_out = hub.terminate(_load("arc_command_client_hello.json"))
    SessionLeaseGrant.model_validate(hello_out[1])
    snap = DirectorySnapshot.model_validate(hub.terminate(_load("arc_command_directory_subscribe.json"))[0])
    ids = {row.channel_id for row in snap.channels}
    assert "site_27175.main" in ids
    assert "site_1999.main" not in ids


def test_directory_multi_endpoint_rows():
    sites = MockSiteDirectory(("site_27175",))
    sites.touch_all(0.0)
    hub = CommandHub(hub_id="hub_dispatch_1", sites=sites, _now=lambda: NOW, _monotonic=lambda: 0.0)
    token = mint_access_token(scopes=["directory.read", "monitor"], sites=["site_27175"], now=NOW)
    _admit(hub, token)
    hub.terminate(_load("arc_command_client_hello.json"))
    snap = DirectorySnapshot.model_validate(hub.terminate(_load("arc_command_directory_subscribe.json"))[0])
    ids = {row.channel_id for row in snap.channels}
    assert "site_27175.main" in ids
    assert "site_27175.ip" in ids
    main = next(r for r in snap.channels if r.channel_id == "site_27175.main")
    ip_row = next(r for r in snap.channels if r.channel_id == "site_27175.ip")
    assert "MHz" in main.label
    assert "IP" in ip_row.label
    assert "MHz" not in ip_row.label