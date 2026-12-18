"""Hub HTTPS discovery document (#603)."""
from __future__ import annotations

import ipaddress
import json
import ssl
import urllib.request
from datetime import datetime, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from arc_command_hub.config import HubSettings
from arc_command_hub.discovery import (
    HUB_DISCOVERY_WELL_KNOWN_PATH,
    build_discovery_document,
    hub_auth_policy_from_settings,
)
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER
from arc_command_hub.management import ManagementServer
from arc_command_hub.mock_sites import MockSiteDirectory
from arc_command_hub.signaling_wss import client_wss_ssl_context
from contracts.arc_command_client import HubDiscoveryDocument


def _settings(**overrides) -> HubSettings:
    base = dict(
        hub_id="hub_dispatch_1",
        management_host="127.0.0.1",
        management_port=19280,
        site_ids=("site_27175",),
        oidc_issuer=LAB_ISSUER,
        local_auth_enabled=True,
        signaling_enabled=False,
        signaling_host="127.0.0.1",
        signaling_port=9281,
        signaling_path="/signaling",
        signaling_transport="wss",
        signaling_clear_ws_opt_in=False,
        signaling_audience=LAB_AUDIENCE,
        management_clear_http_opt_in=True,
        signaling_public_url="wss://hub.lab.example/signaling",
    )
    base.update(overrides)
    return HubSettings(**base)


def _make_localhost_tls(tmpdir):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=timezone.utc))
        .not_valid_after(datetime(2027, 1, 1, tzinfo=timezone.utc))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    tmpdir.mkdir(parents=True, exist_ok=True)
    cert_path = tmpdir / "mgmt.crt"
    key_path = tmpdir / "mgmt.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def test_build_discovery_matches_welcome_auth_policy():
    settings = _settings()
    doc = build_discovery_document(settings)
    assert doc is not None
    hub = CommandHub(
        hub_id=settings.hub_id,
        sites=MockSiteDirectory(settings.site_ids),
        oidc_issuer=settings.oidc_issuer,
        local_auth_enabled=settings.local_auth_enabled,
        hub_audience=settings.signaling_audience,
    )
    welcome_auth = hub._auth_policy()  # noqa: SLF001 — contract parity check
    assert doc.auth_policy == welcome_auth
    assert doc.auth_policy == hub_auth_policy_from_settings(settings)
    assert doc.oidc_issuer == doc.auth_policy.oidc_issuer == LAB_ISSUER
    assert doc.resource_audience == LAB_AUDIENCE
    assert doc.signaling_url == "wss://hub.lab.example/signaling"


def test_discovery_json_omits_secrets_and_jwks_paths():
    settings = _settings(signaling_jwks_path="/secret/jwks.json")
    doc = build_discovery_document(settings)
    assert doc is not None
    blob = json.dumps(doc.model_dump(mode="json"))
    lowered = blob.lower()
    assert "jwks" not in lowered
    assert "/secret" not in lowered
    assert "pem" not in lowered


def test_loopback_http_serves_well_known():
    settings = _settings(management_clear_http_opt_in=True)
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
    )
    mgmt.start()
    try:
        port = mgmt.bound_port
        url = f"http://127.0.0.1:{port}{HUB_DISCOVERY_WELL_KNOWN_PATH}"
        with urllib.request.urlopen(url, timeout=5) as resp:
            payload = json.loads(resp.read().decode())
        doc = HubDiscoveryDocument.model_validate(payload)
        assert doc.hub_id == "hub_dispatch_1"
    finally:
        mgmt.stop()


def test_https_serves_well_known(tmp_path):
    cert_path, key_path = _make_localhost_tls(tmp_path / "tls")
    settings = _settings(
        management_tls_certfile=str(cert_path),
        management_tls_keyfile=str(key_path),
        management_clear_http_opt_in=False,
    )
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
    )
    mgmt.start()
    try:
        port = mgmt.bound_port
        ctx = client_wss_ssl_context(ca_certs=str(cert_path))
        url = f"https://127.0.0.1:{port}{HUB_DISCOVERY_WELL_KNOWN_PATH}"
        with urllib.request.urlopen(url, context=ctx, timeout=5) as resp:
            payload = json.loads(resp.read().decode())
        HubDiscoveryDocument.model_validate(payload)
    finally:
        mgmt.stop()


def test_discovery_hidden_without_clear_http_on_loopback():
    settings = _settings(management_clear_http_opt_in=False)
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
    )
    mgmt.start()
    try:
        port = mgmt.bound_port
        url = f"http://127.0.0.1:{port}{HUB_DISCOVERY_WELL_KNOWN_PATH}"
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(url, timeout=5)
        assert exc_info.value.code == 404
    finally:
        mgmt.stop()