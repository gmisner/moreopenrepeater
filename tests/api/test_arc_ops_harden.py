"""Arc ADR 0011 ops hardening: deny-list, version, rate, DTMF default-off (#393)."""
from __future__ import annotations

from api.arc_deny import is_denied
from api.arc_module import ArcModule
from api.arc_peer import VERSION_UNSUPPORTED, ArcPeerSession
from api.arc_rate_limit import SlidingWindowLimiter
from controller.config import RepeaterConfig
from contracts import new_id, utc_now
from contracts.arc import (
    ARC_SCHEMA_VERSION,
    MediaOffer,
    ServiceClass,
    SessionHello,
)


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def handle_link_event(self, event) -> None:
        self.events.append(event)


def test_deny_site_and_fingerprint():
    assert is_denied(site_id=42, deny_site_ids=[42]) == "deny.site_id"
    assert is_denied(fingerprint="abcd1234ffff", deny_pubkey_hashes=["abcd1234"]) == "deny.pubkey"
    assert is_denied(site_id=1, fingerprint="deadbeef", deny_site_ids=[], deny_pubkey_hashes=[]) is None


def test_sliding_window_limiter():
    lim = SlidingWindowLimiter(limit=3, window_seconds=60.0)
    assert lim.allow(now=1.0) and lim.allow(now=1.1) and lim.allow(now=1.2)
    assert lim.allow(now=1.3) is False
    assert lim.violations == 1
    assert lim.allow(now=70.0) is True


def test_dtmf_from_link_default_off():
    cfg = RepeaterConfig()
    assert cfg.arc.arc_accept_dtmf_from_link is False
    peer = ArcPeerSession(_Sink())
    peer.configure_policy(accept_dtmf_from_link=False)
    assert peer.allows_dtmf_from_link() is False
    assert peer.inject_remote_dtmf("1") is False
    peer.configure_policy(accept_dtmf_from_link=True)
    assert peer.allows_dtmf_from_link() is True
    # Opt-in still does not inject macros (decode path not wired).
    assert peer.inject_remote_dtmf("1") is False


def test_session_hello_version_mismatch_requests_disconnect():
    peer = ArcPeerSession(_Sink())
    peer.configure_peer("127.0.0.1", 4497)
    peer.configure_identity(1)
    peer.mark_session_ready(True)
    peer.set_send_cipher(_PassthroughCipher())
    peer.set_recv_cipher(_PassthroughCipher())
    hello = SessionHello(
        schema_version=ARC_SCHEMA_VERSION,
        message_id=new_id(),
        emitted_at=utc_now(),
        boot_id=new_id(),
        seq=0,
        from_site="site_2",
        to_site="site_1",
        service_class=ServiceClass.AMATEUR,
        site_id=2,
        arc_version=ARC_SCHEMA_VERSION + 1,
        media_offer=MediaOffer(codecs=["opus_nb"]),
    )
    assert peer._on_session_hello(hello) is True
    assert peer.disconnect_requested is True
    assert peer.status()["deny_reason"] == VERSION_UNSUPPORTED
    assert peer.status()["version_rejected"] is True


def test_module_status_exposes_deny_and_dtmf_defaults():
    mod = ArcModule(
        lambda: RepeaterConfig(
            arc_enabled=True,
            arc_deny_site_ids=[9],
            arc_deny_pubkey_hashes=["0123456789abcdef"],
        ),
        service=_Sink(),
    )
    status = mod.status()
    assert status["accept_dtmf_from_link"] is False
    assert status["deny_site_ids"] == [9]
    assert status["deny_pubkey_hashes"] == ["0123456789abcdef"]


def test_check_deny_on_peer_pin_fingerprint():
    peer = ArcPeerSession(_Sink())
    peer.configure_policy(deny_pubkey_hashes=["aabbccdd"])
    peer.set_noise_identity(
        pattern="xx",
        local_fingerprint="1111",
        peer_pin_fingerprint="aabbccdd99",
        handshake_hash_hex=None,
    )
    assert peer.check_deny() == "deny.pubkey"


class _PassthroughCipher:
    def encrypt_with_ad(self, _ad: bytes, plaintext: bytes) -> bytes:
        return plaintext

    def decrypt_with_ad(self, _ad: bytes, ciphertext: bytes) -> bytes:
        return ciphertext
