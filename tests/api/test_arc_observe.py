"""Arc structured observability events (ADR 0011 §24 / #393)."""
from __future__ import annotations

from api.arc_observe import (
    ARC_DENY,
    ARC_DEGRADED,
    ARC_LINK_DOWN,
    ARC_LINK_UP,
    ARC_SESSION_DOWN,
    ARC_SESSION_REJECT,
    ARC_SESSION_UP,
    _scrub,
    emit_arc,
)
from api.arc_peer import VERSION_UNSUPPORTED, ArcPeerSession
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


def test_scrub_drops_secrets_and_audio_fields():
    cleaned = _scrub(
        {
            "peer_host": "100.1.2.3",
            "static_key": "secret",
            "site_static_key": "nope",
            "dtmf": "1234",
            "audio": b"\x00\x01",
            "peer_pin_fingerprint": "abcd",
            "empty": "",
            "none": None,
        }
    )
    assert cleaned == {"peer_host": "100.1.2.3", "peer_pin_fingerprint": "abcd"}


def test_emit_arc_named_events(structured_events):
    emit_arc(ARC_SESSION_UP, "up", correlation_id=new_id(), peer_host="127.0.0.1", static_key="x")
    events = structured_events.named(ARC_SESSION_UP)
    assert len(events) == 1
    assert events[0].context.get("peer_host") == "127.0.0.1"
    assert "static_key" not in events[0].context


def test_session_link_lifecycle_emits_correlated_events(structured_events):
    peer = ArcPeerSession(_Sink())
    peer.configure_peer("127.0.0.1", 4497)
    peer.configure_identity(1, talkgroup_id=9)
    peer.set_noise_identity(
        pattern="xx",
        local_fingerprint="aaaa",
        peer_pin_fingerprint="bbbb",
        handshake_hash_hex="cccc",
    )
    peer.mark_session_ready(True)
    cid = peer.status()["correlation_id"]
    assert cid
    peer.set_keyed(True)
    peer.set_keyed(False)
    peer.mark_session_ready(False)

    names = structured_events.names()
    assert ARC_SESSION_UP in names
    assert ARC_LINK_UP in names
    assert ARC_LINK_DOWN in names
    assert ARC_SESSION_DOWN in names
    for name in (ARC_SESSION_UP, ARC_LINK_UP, ARC_LINK_DOWN, ARC_SESSION_DOWN):
        for event in structured_events.named(name):
            assert event.correlation_id == cid


def test_deny_emits_arc_deny(structured_events):
    peer = ArcPeerSession(_Sink())
    peer.configure_policy(deny_site_ids=[7])
    peer.peer_site_id = 7
    assert peer.check_deny() == "deny.site_id"
    assert peer.check_deny() == "deny.site_id"  # once
    assert [e.event for e in structured_events.named(ARC_DENY)] == [ARC_DENY]
    assert structured_events.named(ARC_DENY)[0].context["reason"] == "deny.site_id"


def test_version_reject_emits_session_reject(structured_events):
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
    rejects = structured_events.named(ARC_SESSION_REJECT)
    assert len(rejects) == 1
    assert rejects[0].context["reason"] == VERSION_UNSUPPORTED


def test_degraded_emits_once(structured_events):
    peer = ArcPeerSession(_Sink())
    peer.configure_policy(degraded_loss_ratio=0.1, degraded_jitter_ms=50.0)
    peer.mark_session_ready(True)
    peer._media_seen = 20
    peer._media_gaps = 10
    peer._jitter_ms = 0.0
    peer._emit_degraded_if_needed()
    peer._emit_degraded_if_needed()
    assert len(structured_events.named(ARC_DEGRADED)) == 1
    assert structured_events.named(ARC_DEGRADED)[0].context["loss_ratio"] == 0.5


def test_reset_emits_session_down(structured_events):
    peer = ArcPeerSession(_Sink())
    peer.mark_session_ready(True)
    cid = peer.status()["correlation_id"]
    peer.reset()
    downs = structured_events.named(ARC_SESSION_DOWN)
    assert downs[-1].correlation_id == cid
    assert peer.status()["correlation_id"] is None


class _PassthroughCipher:
    def encrypt_with_ad(self, _ad: bytes, plaintext: bytes) -> bytes:
        return plaintext

    def decrypt_with_ad(self, _ad: bytes, ciphertext: bytes) -> bytes:
        return ciphertext
