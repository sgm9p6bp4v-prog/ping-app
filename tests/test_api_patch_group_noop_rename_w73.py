"""Regression tests for no-op group rename broadcasts and reconciles in netping.api.patch_group."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from netping.api import router
from netping.store import Store


class _RecordingHub:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def broadcast(self, message: dict) -> None:
        self.events.append(message)


class _RecordingScheduler:
    def __init__(self) -> None:
        self.reconcile_calls = 0

    def reconcile(self, hosts, *, disabled_groups=None) -> None:
        self.reconcile_calls += 1


async def _make_app(tmp_path: Path):
    import asyncio

    store = Store(tmp_path / "ping.db")
    await store.open()
    await store.create_host(name="gw", address="192.0.2.1", group_name="external")

    hub = _RecordingHub()
    scheduler = _RecordingScheduler()
    app = FastAPI()
    app.include_router(router)
    app.state.store = store
    app.state.hub = hub
    app.state.scheduler = scheduler
    app.state.monitoring = None
    app.state.reconcile_lock = asyncio.Lock()
    return app, store, hub, scheduler


@pytest.mark.asyncio
async def test_patch_group_real_rename_broadcasts_group_renamed_and_reconciles(
    tmp_path: Path,
) -> None:
    app, store, hub, scheduler = await _make_app(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            resp = await client.patch("/api/groups/external", json={"name": "lan"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "lan"
        assert [evt["type"] for evt in hub.events] == ["group_renamed", "group_updated"]
        assert hub.events[0]["old_name"] == "external"
        assert hub.events[0]["group"]["name"] == "lan"
        assert scheduler.reconcile_calls == 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_patch_group_same_name_does_not_broadcast_group_renamed_or_reconcile(
    tmp_path: Path,
) -> None:
    app, store, hub, scheduler = await _make_app(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            resp = await client.patch(
                "/api/groups/external", json={"name": " external ", "collapsed": True}
            )
        assert resp.status_code == 200
        assert resp.json()["name"] == "external"
        assert resp.json()["collapsed"] is True
        assert [evt["type"] for evt in hub.events] == ["group_updated"]
        assert scheduler.reconcile_calls == 0
    finally:
        await store.close()
