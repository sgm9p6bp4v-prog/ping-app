"""Regression cases for runtime access, subprocess cleanup and SQLite capacity."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from netping import api, pinger
from netping.app import create_app
from netping.config import reset_settings
from netping.store import Sample

PROXY_TOKEN = "test-fixture-" + "0" * 24


@pytest.fixture
def settings_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PING_DB_PATH", str(tmp_path / "test.sqlite"))
    reset_settings()
    yield monkeypatch
    reset_settings()


def test_non_loopback_configuration_requires_proxy(settings_env):
    settings_env.setenv("PING_BIND_HOST", "0.0.0.0")
    with pytest.raises(ValidationError, match="non-loopback bind requires"):
        create_app()


async def test_non_loopback_rest_does_not_reach_store(settings_env):
    app = create_app()
    transport = ASGITransport(app=app, client=("192.0.2.10", 1234), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        for response in (
            await client.get("/api/hosts"),
            await client.post("/api/monitoring/stop", headers={"X-Requested-With": "fetch"}),
            await client.get("/"),
        ):
            assert response.status_code == 403


async def test_local_dashboard_and_health(settings_env):
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert (await client.get("/api/hosts")).json() == []
            assert (await client.get("/healthz")).json()["status"] == "ok"
            response = await client.get("/api/hosts", headers={"Host": "unknown.invalid"})
            assert response.status_code == 403


async def test_proxy_mode_requires_key_for_rest_and_websocket(settings_env):
    settings_env.setenv("PING_PROXY_TOKEN", PROXY_TOKEN)
    settings_env.setenv("PING_CORS_ORIGINS", '["https://proxy.invalid"]')
    app = create_app()
    headers = {"X-Ping-Proxy-Token": PROXY_TOKEN}
    blocked = {**headers, "Origin": "https://proxy.invalid:9443"}
    allowed = {**headers, "Origin": "https://proxy.invalid"}
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=("192.0.2.10", 1234))
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert (await client.get("/api/hosts")).status_code == 403
            assert (await client.get("/api/hosts", headers=headers)).json() == []
            response = await client.post("/api/monitoring/stop", headers=headers)
            assert response.status_code == 403
        assert (await websocket_exchange(app, {}))[0]["type"] == "websocket.close"
        assert (await websocket_exchange(app, blocked))[0]["type"] == "websocket.close"
        accepted = await websocket_exchange(app, allowed)
        assert [event["type"] for event in accepted[:2]] == ["websocket.accept", "websocket.send"]


@pytest.mark.parametrize(
    ("presented", "status"),
    [
        ([], 403),
        ([b""], 403),
        ([PROXY_TOKEN[:-1].encode()], 403),
        ([(PROXY_TOKEN[:-1] + "1").encode()], 403),
        ([PROXY_TOKEN[:-1].encode() + b"\xff"], 403),
        ([b"incorrect", PROXY_TOKEN.encode()], 403),
        ([PROXY_TOKEN.encode(), PROXY_TOKEN.encode()], 403),
        ([PROXY_TOKEN.encode()], 200),
    ],
    ids=["missing", "empty", "short", "wrong-byte", "non-ascii", "mixed", "duplicate", "exact"],
)
async def test_proxy_authentication_requires_one_exact_header(settings_env, presented, status):
    settings_env.setenv("PING_PROXY_TOKEN", PROXY_TOKEN)
    settings_env.setenv("PING_CORS_ORIGINS", '["https://proxy.invalid"]')
    app = create_app()
    transport = ASGITransport(app=app, client=("192.0.2.10", 1234))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="https://proxy.invalid") as client,
    ):
        response = await client.get(
            "/api/hosts", headers=[(b"x-ping-proxy-token", value) for value in presented],
        )
    assert response.status_code == status


async def websocket_exchange(app, headers):
    scope = {
        "type": "websocket",
        "scheme": "ws",
        "path": "/ws",
        "root_path": "",
        "query_string": b"",
        "client": ("192.0.2.10", 1234),
        "server": ("127.0.0.1", 80),
        "headers": [
            (key.lower().encode(), value.encode())
            for key, value in {"Host": "127.0.0.1", **headers}.items()
        ],
    }
    incoming = iter([{"type": "websocket.connect"}, {"type": "websocket.disconnect", "code": 1000}])
    output = []

    async def receive():
        return next(incoming)

    async def send(event):
        output.append(event)

    await asyncio.wait_for(app(scope, receive, send), timeout=2)
    return output


async def test_cancelled_ping_kills_and_waits_for_child(monkeypatch):
    started = asyncio.Event()
    stalled = asyncio.Event()

    class Child:
        returncode = None
        killed = False
        waited = False

        async def communicate(self):
            started.set()
            if not self.killed:
                await stalled.wait()
            return b"", b""

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.waited = True
            return self.returncode

    child = Child()
    monkeypatch.setattr(pinger.asyncio, "create_subprocess_exec", AsyncMock(return_value=child))
    task = asyncio.create_task(pinger.do_ping("192.0.2.1"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert child.killed and child.waited


async def test_parallel_create_respects_host_cap(settings_env, monkeypatch):
    app = create_app()
    async with app.router.lifespan_context(app):
        store = app.state.store
        async with store._conn() as db:
            await db.executemany("INSERT INTO hosts(name,address) VALUES (?,?)",
                                 [(f"fixture-{i}", "192.0.2.1") for i in range(api.HOST_CAP - 1)])
            await db.commit()
        create = store.create_host
        both = asyncio.Event()
        arrivals = 0

        async def create_when_both_ready(**kwargs):
            nonlocal arrivals
            arrivals += 1
            if arrivals == 2:
                both.set()
            await asyncio.wait_for(both.wait(), timeout=2)
            return await create(**kwargs)

        monkeypatch.setattr(store, "create_host", create_when_both_ready)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            response = await asyncio.gather(*(
                client.post("/api/hosts", json={"name": name, "address": "192.0.2.1"},
                            headers={"X-Requested-With": "fetch"})
                for name in ("a", "b")
            ))
        assert sorted(item.status_code for item in response) == [201, 409]
        assert len(await store.list_hosts()) == api.HOST_CAP


async def test_packet_mode_rejects_empty_roster(settings_env):
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            response = await client.post(
                "/api/monitoring/start", json={"packet_limit": 2},
                headers={"X-Requested-With": "fetch"},
            )
            assert response.status_code == 409
            assert (await client.get("/api/monitoring")).json()["active"] is False


async def test_packet_mode_stops_each_host_at_limit(settings_env, monkeypatch):
    counts = {"192.0.2.1": 0, "192.0.2.2": 0}

    async def fake_ping(address, **kwargs):
        counts[address] += 1
        if address == "192.0.2.2":
            await asyncio.sleep(0.7)
        return {"ts": "2026-01-01T00:00:00.000000Z", "rtt_ms": 1, "success": True, "error": None}

    monkeypatch.setattr(pinger, "do_ping", fake_ping)
    monkeypatch.setattr(pinger.random, "uniform", lambda *_: 0)
    app = create_app()
    async with app.router.lifespan_context(app):
        for address in counts:
            await app.state.store.create_host(name=address, address=address, interval_s=0.2)
        monitor = app.state.monitoring
        await monitor.start(packet_limit=2)
        async with asyncio.timeout(4):
            while monitor.status()["active"]:
                await asyncio.sleep(0.02)

    assert counts == {"192.0.2.1": 2, "192.0.2.2": 2}


async def test_health_reflects_failed_writer_and_recovery(settings_env, monkeypatch):
    app = create_app()
    async with app.router.lifespan_context(app):
        store = app.state.store
        row = await store.create_host(name="sample", address="192.0.2.1")
        await store.enqueue_sample(Sample(row.id, "2026-01-01T00:00:00.000000Z", 1, True, None))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert (await client.get("/healthz")).status_code == 200
            with monkeypatch.context() as failed:
                failed.setattr(store, "_insert_samples", AsyncMock(side_effect=OSError("test")))
                await store._flush_now()
                assert (await client.get("/api/hosts")).status_code == 200
                assert (await client.get("/healthz")).status_code == 503
            await store._flush_now()
            assert (await client.get("/healthz")).status_code == 200


async def test_removing_last_packet_target_stops_pending_run(settings_env, monkeypatch):
    app = create_app()
    monkeypatch.setattr(pinger.random, "uniform", lambda *_: 0)
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_ping(*args, **kwargs):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(pinger, "do_ping", slow_ping)
    async with app.router.lifespan_context(app):
        host = await app.state.store.create_host(name="last", address="192.0.2.1")
        transport = ASGITransport(app=app)
        headers = {"X-Requested-With": "fetch"}
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            response = await client.post("/api/monitoring/start", json={"packet_limit": 2}, headers=headers)
            assert response.status_code == 200
            await asyncio.wait_for(started.wait(), 2)
            result = await client.delete(f"/api/hosts/{host.id}", headers=headers)
            assert result.status_code == 204
            assert not (await client.get("/api/monitoring")).json()["active"]
            await asyncio.wait_for(cancelled.wait(), 2)
