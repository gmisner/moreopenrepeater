"""Hub HTTPS discovery document (#603)."""
from __future__ import annotations

import ipaddress
import json
import urllib.error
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
    resolve_signaling_url,
)
from arc_command_hub.hub import CommandHub
from arc_command_hub.lab_tokens import LAB_AUDIENCE, LAB_ISSUER, write_lab_issuer_files
from arc_command_hub.management import ManagementServer
from arc_command_hub.mock_sites import MockSiteDirectory
from arc_command_hub.signaling_wss import (
    client_wss_ssl_context,
    load_wss_ssl_context,
    run_signaling_thread,
    stop_signaling_thread,
)
from contracts.arc_command_client import HubDiscoveryDocument


def _settings_merged(**overrides) -> HubSettings:
    base = dict(
        hub_id="hub_dispatch_1",
        management_host="127.0.0.1",
        management_port=19280,
        site_ids=("site_27175",),
        oidc_issuer=LAB_ISSUER,
        local_auth_enabled=True,
        signaling_enabled=True,
        signaling_host="127.0.0.1",
        signaling_port=9281,
        signaling_path="/signaling",
        signaling_transport="wss",
        signaling_clear_ws_opt_in=False,
        signaling_audience=LAB_AUDIENCE,
        management_clear_http_opt_in=True,
        signaling_public_host="hub.lab.example",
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
    settings = _settings_merged()
    doc = build_discovery_document(settings, bound_signaling_port=9281)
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
    assert doc.signaling_url == "wss://hub.lab.example:9281/signaling"


def test_build_discovery_fail_closed_without_live_listener():
    settings = _settings_merged(signaling_enabled=False)
    assert build_discovery_document(settings, bound_signaling_port=None) is None
    assert build_discovery_document(_settings_merged(), bound_signaling_port=None) is None


def test_resolve_signaling_url_rejects_credentials_and_query():
    assert resolve_signaling_url(
        _settings_merged(signaling_public_url="wss://user:secret@hub.lab.example/signaling"),
        bound_port=9281,
    ) is None
    assert resolve_signaling_url(
        _settings_merged(signaling_public_url="wss://hub.lab.example/signaling?x=1"),
        bound_port=9281,
    ) is None


def test_discovery_json_omits_secrets_and_jwks_paths():
    settings = _settings_merged(signaling_jwks_path="/secret/jwks.json")
    doc = build_discovery_document(settings, bound_signaling_port=9281)
    assert doc is not None
    blob = json.dumps(doc.model_dump(mode="json"))
    lowered = blob.lower()
    assert "jwks" not in lowered
    assert "/secret" not in lowered
    assert "pem" not in lowered
    assert "watch_read" not in lowered


def _start_signaling(tmp_path, **settings_overrides):
    jwks_path, _ = write_lab_issuer_files(tmp_path / "issuer")
    settings = _settings_merged(signaling_jwks_path=str(jwks_path), **settings_overrides)
    if settings.signaling_transport == "wss":
        cert_path, key_path = _make_localhost_tls(tmp_path / "sig-tls")
        ssl_ctx = load_wss_ssl_context(certfile=str(cert_path), keyfile=str(key_path))
        server, handle = run_signaling_thread(
            settings,
            host=settings.signaling_host,
            port=0,
            path=settings.signaling_path,
            transport="wss",
            clear_ws_opt_in=False,
            ssl_context=ssl_ctx,
        )
        return settings, server, handle, cert_path
    server, handle = run_signaling_thread(
        settings,
        host=settings.signaling_host,
        port=0,
        path=settings.signaling_path,
        transport="ws",
        clear_ws_opt_in=True,
    )
    return settings, server, handle, None


def test_loopback_http_serves_well_known_with_live_clear_ws(tmp_path):
    settings, signaling, handle, _ = _start_signaling(
        tmp_path,
        signaling_transport="ws",
        signaling_clear_ws_opt_in=True,
        signaling_public_host="127.0.0.1",
        signaling_public_url=None,
    )
    bound = signaling.bound_port
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
        signaling_bound_port=lambda: bound,
    )
    mgmt.start()
    try:
        port = mgmt.bound_port
        url = f"http://127.0.0.1:{port}{HUB_DISCOVERY_WELL_KNOWN_PATH}"
        with urllib.request.urlopen(url, timeout=5) as resp:
            payload = json.loads(resp.read().decode())
        doc = HubDiscoveryDocument.model_validate(payload)
        assert doc.signaling_url == f"ws://127.0.0.1:{bound}/signaling"
    finally:
        mgmt.stop()
        stop_signaling_thread(signaling, handle)


def test_https_serves_well_known_with_live_wss(tmp_path):
    settings, signaling, handle, _cert_path = _start_signaling(
        tmp_path,
        signaling_public_url="wss://hub.lab.example/signaling",
    )
    bound = signaling.bound_port
    mgmt_cert, mgmt_key = _make_localhost_tls(tmp_path / "mgmt-tls")
    settings = _settings_merged(
        signaling_enabled=True,
        signaling_jwks_path=settings.signaling_jwks_path,
        signaling_public_url="wss://hub.lab.example/signaling",
        management_tls_certfile=str(mgmt_cert),
        management_tls_keyfile=str(mgmt_key),
        management_clear_http_opt_in=False,
    )
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
        signaling_bound_port=lambda: bound,
    )
    mgmt.start()
    try:
        port = mgmt.bound_port
        ctx = client_wss_ssl_context(ca_certs=str(mgmt_cert))
        url = f"https://127.0.0.1:{port}{HUB_DISCOVERY_WELL_KNOWN_PATH}"
        with urllib.request.urlopen(url, context=ctx, timeout=5) as resp:
            payload = json.loads(resp.read().decode())
        doc = HubDiscoveryDocument.model_validate(payload)
        assert doc.signaling_url == "wss://hub.lab.example/signaling"
    finally:
        mgmt.stop()
        stop_signaling_thread(signaling, handle)


def test_discovery_hidden_without_clear_http_on_loopback():
    settings = _settings_merged(management_clear_http_opt_in=False)
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
        signaling_bound_port=lambda: 9281,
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


def test_discovery_404_when_signaling_not_running(tmp_path):
    jwks_path, _ = write_lab_issuer_files(tmp_path / "issuer")
    settings = _settings_merged(
        signaling_jwks_path=str(jwks_path),
        management_clear_http_opt_in=True,
    )
    mgmt = ManagementServer(
        host="127.0.0.1",
        port=0,
        hub_id=settings.hub_id,
        settings=settings,
        signaling_bound_port=lambda: None,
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