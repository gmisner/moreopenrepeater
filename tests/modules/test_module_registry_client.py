"""Stdlib client for module lifecycle announce."""
from __future__ import annotations

from contracts import Header, ModuleAnnounce, Source, new_id, utc_now
from contracts.module_registry_client import post_module_announce
from modules.reference import build_manifest


def test_post_module_announce_uses_opener_and_returns_false_on_error():
    manifest = build_manifest(health_port=9199)
    announce = ModuleAnnounce(
        header=Header(
            schema_version=1,
            message_id=new_id(),
            emitted_at=utc_now(),
            boot_id=new_id(),
            seq=0,
            source=Source(module="reference", version="0.1.0"),
        ),
        manifest=manifest,
    )

    def boom(*_args, **_kwargs):
        raise OSError("down")

    assert post_module_announce("http://127.0.0.1:9/announce", announce, opener=boom) is False
