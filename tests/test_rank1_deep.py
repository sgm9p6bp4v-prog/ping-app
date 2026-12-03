from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import closing
from unittest.mock import AsyncMock

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from netping import network
from netping.api import router
from netping.app import create_app
from netping.config import reset_settings
from netping.pinger import PingScheduler
from netping.store import Event, Sample, Store
from netping.ws import WebSocketHub

TS = "2026-12-02T18:00:00.000000Z"


@pytest.fixture
async def local(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    await store.open()
    app = FastAPI()
    app.state.store = store
    app.state.hub = WebSocketHub()
    app.include_router(router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://fixture.invalid") as client:
        yield store, client
    await store.close()


async def test_pd1_new_target_does_not_inherit_measurements(local):
    store, client = local
    host = await store.create_host(name="Fixture", address="192.0.2.10")
    await store.enqueue_sample(Sample(host.id, TS, 17.0, True, None))
    await store.enqueue_event(Event(host.id, TS, "outage_start", "synthetic outage"))
    await store._flush_now()
    uri = f"/api/hosts/{host.id}"
    assert (await client.patch(uri, json={"name": "Renamed"})).status_code == 200
    assert (await client.get(uri + "/history")).json()["count"] == 1
    updated = (await client.patch(uri, json={"address": "192.0.2.11"})).json()
    assert (await client.get(uri + "/history")).json()["samples"] == []
    assert (await client.get("/api/events", params={"host_id": host.id})).json() == []
    assert updated["target_version"] == 2
    await store.enqueue_sample(Sample(host.id, TS, 19.0, True, None, target_version=1))
    await store._flush_now()
    assert (await client.get(uri + "/history")).json()["count"] == 0
    archived = (await client.get(uri + "/history", params={"target_version": 1})).json()
    assert archived["target_address"] == "192.0.2.10"
    assert {row["rtt_ms"] for row in archived["samples"]} == {17.0, 19.0}
    targets = (await client.get(uri + "/targets")).json()
    assert {target["version"] for target in targets} == {1, 2}


async def test_pd1_next_target_does_not_close_old_outage(local, monkeypatch):
    store, _ = local
    host = await store.create_host(name="Fixture", address="192.0.2.10", interval_s=0.2)
    old_outage, new_sample = asyncio.Event(), asyncio.Event()

    async def probe(address, **kwargs):
        success = address == "192.0.2.11"
        return {"ts": TS, "success": success, "rtt_ms": 3.0 if success else None,
                "error": None if success else "synthetic timeout"}

    async def broadcast(message):
        if message.get("evt_type") == "outage_start":
            old_outage.set()
        if message["type"] == "sample" and message.get("target_version") == 2:
            new_sample.set()

    monkeypatch.setattr("netping.pinger.do_ping", probe)
    scheduler = PingScheduler(store, broadcaster=broadcast)
    await scheduler.start()
    try:
        await asyncio.wait_for(old_outage.wait(), 3)
        assert await store.update_host(host.id, address="192.0.2.11")
        scheduler.reconcile(await store.list_hosts())
        await asyncio.wait_for(new_sample.wait(), 3)
    finally:
        await scheduler.stop()
    await store._flush_now()
    archived = await store.events(host.id, target_version=1)
    assert [row["type"] for row in archived] == ["outage_start"]
    assert await store.events(host.id) == []
    assert [row["rtt_ms"] for row in await store.history(host.id)] == [3.0]


async def test_pd2_group_and_change_are_committed_together(local):
    store, client = local
    host = await store.create_host(name="Fixture", address="192.0.2.10")
    uri = f"/api/hosts/{host.id}"
    assert (await client.patch(uri, json={"group_name": "New fixture"})).status_code == 200
    with closing(sqlite3.connect(store.db_path)) as db:
        assert db.execute("SELECT enabled FROM groups WHERE name='New fixture'").fetchone() == (1,)
        db.executescript("""CREATE TRIGGER reject_test_host BEFORE UPDATE ON hosts BEGIN
                               SELECT RAISE(ABORT, 'synthetic rollback');
                           END;""")
    with pytest.raises(sqlite3.IntegrityError):
        await store.update_host(host.id, group_name="Uncommitted")
    readonly = f"file:{store.db_path}?mode=ro"
    with closing(sqlite3.connect(readonly, uri=True)) as db:
        assert db.execute("SELECT 1 FROM groups WHERE name='Uncommitted'").fetchone() is None


async def test_pd2_upgrade_backfills_groups_and_get_does_not_need_write_lock(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE hosts (
                id INTEGER PRIMARY KEY, name TEXT, address TEXT, group_name TEXT,
                interval_s REAL, enabled INTEGER, created_at TEXT
            );
            INSERT INTO hosts VALUES (1, 'Fixture', '192.0.2.10', 'Old / Group', 5, 1, '2026-01-01');
        """)
    store = Store(path)
    await store.open()
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            assert db.execute("SELECT enabled FROM groups WHERE name = 'Old / Group'").fetchone() == (1,)
            groups = await asyncio.wait_for(store.list_groups(), 1)
            assert any(group.name == "Old / Group" for group in groups)
        assert (await store.targets(1))[0]["address"] == "192.0.2.10"
    finally:
        await store.close()


async def test_pd3_group_name_roundtrip_with_slash(local):
    _, client = local
    name = "Büro / Lager"
    assert (await client.post("/api/hosts", json={"name": "Fixture", "address": "192.0.2.10",
                                               "group_name": name})).status_code == 201
    changed = "Büro / Archiv"
    result = await client.patch("/api/groups", params={"name": name}, json={"name": changed, "enabled": False})
    assert result.status_code == 200
    assert result.json()["name"] == changed and not result.json()["enabled"]
    query = {"name": changed}
    cidr = "192.0.2.0/28"
    assert (await client.post("/api/group-cidrs", params=query, json={"cidr": cidr})).status_code == 201
    assert (await client.get("/api/group-cidrs", params=query)).json() == [cidr]
    assert (await client.delete("/api/group-cidrs", params={**query, "cidr": cidr})).status_code == 204
    assert (await client.delete("/api/groups", params=query)).status_code == 204
    assert (await client.patch("/api/groups", params={"name": "  "}, json={"enabled": False})).status_code == 422
    assert (await client.post("/api/group-cidrs", params={"name": "  "}, json={"cidr": cidr})).status_code == 422


async def test_pd4_slow_socket_is_closed_and_other_socket_keeps_updates():
    class Socket:
        client_state = WebSocketState.CONNECTED

        def __init__(self, *, slow=False):
            self.slow = slow
            self.accept = AsyncMock()
            self.close = AsyncMock()
            self.frames = []

        async def send_text(self, body):
            if self.slow:
                await asyncio.Event().wait()
            self.frames.append(body)

    hub = WebSocketHub()
    slow, other = Socket(slow=True), Socket()
    ended = await hub.connect(slow)
    await hub.connect(other)
    await hub.broadcast({"type": "first"})
    assert slow.close.await_count == 1
    assert ended.is_set()
    await hub.broadcast({"type": "next"})
    assert len(other.frames) == 2
    replacement = Socket()
    await hub.connect(replacement)
    await hub.snapshot_to(replacement, [{"type": "snapshot", "hosts": [{"id": 1}]}])
    assert '"type": "snapshot"' in replacement.frames[0]


def test_pd4_real_websocket_endpoint_closes_and_reconnects(tmp_path, monkeypatch):
    monkeypatch.setenv("PING_DB_PATH", str(tmp_path / "ws.sqlite"))
    send_text = WebSocket.send_text

    async def send_with_blocked_socket(ws, data):
        if ws.query_params.get("slow") == "1" and json.loads(data)["type"] == "host_created":
            await asyncio.Event().wait()
        await send_text(ws, data)

    monkeypatch.setattr(WebSocket, "send_text", send_with_blocked_socket)
    reset_settings()
    try:
        with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
            origin = {"origin": "http://127.0.0.1"}
            endpoint = "ws://127.0.0.1/ws"
            with client.websocket_connect(endpoint, headers=origin) as healthy:
                assert healthy.receive_json()["hosts"] == []
                with client.websocket_connect(endpoint + "?slow=1", headers=origin) as slow:
                    assert slow.receive_json()["hosts"] == []
                    result = client.post("/api/hosts", headers={"X-Requested-With": "fetch"},
                                         json={"name": "Fixture", "address": "192.0.2.10"})
                    assert result.status_code == 201
                    assert healthy.receive_json()["host"]["id"] == result.json()["id"]
                    with pytest.raises(WebSocketDisconnect) as closed:
                        slow.receive_json()
                    assert closed.value.code == 1011
                with client.websocket_connect(endpoint, headers=origin) as replacement:
                    assert replacement.receive_json()["hosts"] == [result.json()]
    finally:
        reset_settings()


def test_pd8_missing_and_returning_adapter_match_ui_and_binding(monkeypatch):
    interfaces = [network.NetworkInterface("fixture0", ["192.0.2.20"], is_default=True)]
    monkeypatch.setattr(network, "detect_default_interface", lambda: "fixture0")
    monkeypatch.setattr(network, "list_network_interfaces", lambda: interfaces.copy())
    monkeypatch.setattr(network, "source_address_for_interface", lambda name: None)
    missing = network.interface_snapshot("fixture1")
    assert missing["selected"] == "auto"
    assert network.ping_binding_for_selection("fixture1") == (None, None)
    assert missing["configured"] == "fixture1" and missing["fallback"]
    interfaces.append(network.NetworkInterface("fixture1", ["192.0.2.21"]))
    restored = network.interface_snapshot("fixture1")
    assert restored["selected"] == "fixture1" and not restored["fallback"]
    assert network.ping_binding_for_selection("fixture1") == ("fixture1", "192.0.2.21")


async def test_pd8_startup_and_failed_attempt_follow_the_same_binding(tmp_path, monkeypatch):
    db_path = tmp_path / "startup.sqlite"
    store = Store(db_path)
    await store.open()
    await store.set_setting("ping_interface", "fixture1")
    host = await store.create_host(name="Fixture", address="192.0.2.10", interval_s=0.2)
    await store.close()
    monkeypatch.setenv("PING_DB_PATH", str(db_path))
    default = network.NetworkInterface("fixture0", ["192.0.2.20"], is_default=True)
    fixed = network.NetworkInterface("fixture1", ["192.0.2.21"])
    interfaces = [default]
    monkeypatch.setattr(network, "list_network_interfaces", lambda: interfaces.copy())
    attempts = []
    recorded = asyncio.Event()

    async def probe(_address, *, interface, source_address, **kwargs):
        attempts.append((interface, source_address))
        if interface == fixed.name:
            interfaces.remove(fixed)
            return {"ts": TS, "success": False, "rtt_ms": None, "error": "removed fixture interface"}
        return {"ts": TS, "success": True, "rtt_ms": 4.0, "error": None}

    monkeypatch.setattr("netping.pinger.do_ping", probe)
    reset_settings()
    try:
        app = create_app()
        async with app.router.lifespan_context(app):
            scheduler = app.state.scheduler
            assert app.state.network_snapshot["configured"] == fixed.name
            assert app.state.network_snapshot["fallback"] is True
            assert scheduler.ping_interface is None
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
                interfaces.append(fixed)
                response = await client.get("/api/network/interfaces")
                assert response.json()["binding"]["interface"] == scheduler.ping_interface == fixed.name
                scheduler.sample_observer = lambda _host_id: recorded.set()
                await scheduler.start()
                try:
                    await asyncio.wait_for(recorded.wait(), 3)
                finally:
                    await scheduler.stop()
                await app.state.store._flush_now()
                assert attempts == [(fixed.name, fixed.addresses[0]), (None, None)]
                assert [row["rtt_ms"] for row in await app.state.store.history(host.id)] == [4.0]
                assert await app.state.store.get_setting("ping_interface") == fixed.name
                assert app.state.network_snapshot["fallback"] is True
    finally:
        reset_settings()
