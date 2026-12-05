"""Hardening tests for netping.api monitoring, CIDR/interface validation, and event query bounds."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from netping.api import NetworkInterfacePatch, _normalize_cidr, router
from netping.monitoring import MonitoringController, NoMonitoringTargetsError
from netping.pinger import PingScheduler
from netping.store import Store
from netping.ws import WebSocketHub


@pytest.fixture
async def api_client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    hub = WebSocketHub()
    scheduler = PingScheduler(store, max_concurrent=4, timeout_s=0.5)
    monitoring = MonitoringController(scheduler, hub, duration_s=2)

    app = FastAPI()
    app.include_router(router)
    app.state.store = store
    app.state.hub = hub
    app.state.scheduler = scheduler
    app.state.monitoring = monitoring
    app.state.reconcile_lock = asyncio.Lock()

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await monitoring.shutdown()
    await store.close()


@pytest.mark.asyncio
async def test_monitoring_start_without_body_returns_409_when_no_targets(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    hub = WebSocketHub()
    monitoring = AsyncMock()
    monitoring.start = AsyncMock(side_effect=NoMonitoringTargetsError("no monitoring targets"))

    app = FastAPI()
    app.include_router(router)
    app.state.store = store
    app.state.hub = hub
    app.state.monitoring = monitoring

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/monitoring/start")
    await store.close()

    assert response.status_code == 409


@pytest.mark.parametrize("bad_name", ["   ", "\t", "auto\r\n", "en0\n", "en0\x00", "en0\x7f"])
def test_network_interface_patch_rejects_whitespace_and_control_chars(bad_name: str) -> None:
    with pytest.raises(ValidationError):
        NetworkInterfacePatch(name=bad_name)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_name", ["   ", "auto\r\n", "auto\n"])
async def test_patch_network_interface_endpoint_rejects_whitespace_and_control_chars(
    api_client: httpx.AsyncClient, bad_name: str
) -> None:
    response = await api_client.patch("/api/network/interface", json={"name": bad_name})
    assert response.status_code == 422


@pytest.mark.parametrize("bad_cidr", ["10.0.0.0/24\r\n", "\n10.0.0.0/24", "10.0.0.0/24\t"])
def test_normalize_cidr_rejects_control_characters(bad_cidr: str) -> None:
    with pytest.raises(ValueError, match="control"):
        _normalize_cidr(bad_cidr)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_host_id", [0, -1, -99])
async def test_events_endpoint_rejects_non_positive_host_id(
    api_client: httpx.AsyncClient, bad_host_id: Any
) -> None:
    response = await api_client.get("/api/events", params={"host_id": bad_host_id})
    assert response.status_code == 422
