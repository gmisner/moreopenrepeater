"""Draft logd query contracts (Stage 6 slice 1, #232): fixtures and live responses match schemas.

Simulation only — no compose, no Pi, no RF.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

import jsonschema
import pytest

from contracts import LogEvent, Severity
from logd.server import Collector, QueryServer
from logd.store import EventStore

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "docs" / "contracts" / "schema"
FIXTURE_DIR = ROOT / "docs" / "contracts" / "fixtures" / "logd"

BOOT = "b0000000000000000000000000000001"


@pytest.fixture
def run_dir():
    path = Path(tempfile.mkdtemp(prefix="mor-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text())


def _validate(instance: dict, schema_file: str) -> None:
    jsonschema.validate(instance, _schema(schema_file))


@pytest.mark.parametrize(
    ("fixture", "schema"),
    [
        ("health.example.json", "logd_health.v1.json"),
    ],
)
def test_example_fixtures_match_draft_schemas(fixture: str, schema: str) -> None:
    _validate(json.loads((FIXTURE_DIR / fixture).read_text()), schema)


def test_live_collector_responses_match_draft_schemas(run_dir: Path) -> None:
    """One event through intake; query socket answers match the documented shapes."""
    from datetime import datetime, timezone

    async def run() -> dict[str, dict]:
        store = EventStore(None)
        events = run_dir / "events.sock"
        query = run_dir / "query.sock"
        collector = Collector(store, events, flush_seconds=0.05)
        http = QueryServer(collector, query)
        await collector.start()
        await http.start()
        try:
            event = LogEvent(
                time=datetime.now(timezone.utc),
                boot_id=BOOT,
                seq=0,
                severity=Severity.WARNING,
                event="test.boundary",
                module="test",
                module_version="0.0.0",
                message="contract check",
                context={"ok": True},
            )
            import socket

            sender = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            try:
                sender.sendto(event.to_json_line().encode(), str(events))
            finally:
                sender.close()

            deadline = asyncio.get_running_loop().time() + 5
            while store.stats()["events"] < 1:
                assert asyncio.get_running_loop().time() < deadline
                await asyncio.sleep(0.02)

            async def get(path: str) -> dict:
                reader, writer = await asyncio.open_unix_connection(str(query))
                writer.write(f"GET {path} HTTP/1.1\r\nHost: logd\r\n\r\n".encode())
                await writer.drain()
                data = await asyncio.wait_for(reader.read(), 10)
                writer.close()
                _, _, body = data.partition(b"\r\n\r\n")
                return json.loads(body)

            return {
                "health": await get("/health"),
                "stats": await get("/stats"),
                "gaps": await get("/gaps?limit=5"),
                "events": await get("/events?event=test.boundary&limit=5"),
            }
        finally:
            await http.stop()
            await collector.stop()
            store.close()

    bodies = asyncio.run(run())
    _validate(bodies["health"], "logd_health.v1.json")
    _validate(bodies["stats"], "logd_stats.v1.json")
    _validate(bodies["gaps"], "logd_gaps.v1.json")
    _validate(bodies["events"], "logd_events_page.v1.json")
    assert bodies["events"]["events"][0]["event"] == "test.boundary"