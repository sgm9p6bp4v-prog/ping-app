"""Regression tests for netping.api input validation, history bounds, and suggestion resilience."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from netping.api import router
from netping.app import CSRFGuardMiddleware
from netping.store import Store
from netping.ws import WebSocketHub


@pytest.fixture
async def api_env(tmp_path: Path) -> AsyncIterator[tuple[AsyncClient, Store]]:
    app = FastAPI()
    app.add_middleware(CSRFGuardMiddleware)
    app.include_router(router)
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    store.start_writer()
    app.state.store = store
    app.state.hub = WebSocketHub()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"X-Requested-With": "fetch"},
    ) as client:
        yield client, store
    await store.close()


@pytest.mark.parametrize(
    "bad_name",
    ["   ", "srv\r\n", "srv\x00"],
    ids=["whitespace-only", "crlf", "nul-byte"],
)
async def test_create_host_rejects_blank_or_control_char_name(
    api_env: tuple[AsyncClient, Store], bad_name: str
) -> None:
    client, _ = api_env
    response = await client.post("/api/hosts", json={"name": bad_name, "address": "1.1.1.1"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "bad_name",
    ["   ", "srv\x7f"],
    ids=["whitespace-only", "del-control"],
)
async def test_patch_host_rejects_blank_or_control_char_name(
    api_env: tuple[AsyncClient, Store], bad_name: str
) -> None:
    client, _ = api_env
    created = (await client.post("/api/hosts", json={"name": "valid", "address": "1.1.1.1"})).json()
    response = await client.patch(f"/api/hosts/{created['id']}", json={"name": bad_name})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "endpoint",
    ["/api/suggestions/accept", "/api/suggestions/dismiss"],
    ids=["accept", "dismiss"],
)
async def test_suggestion_action_rejects_blank_group_name_with_422(
    api_env: tuple[AsyncClient, Store], endpoint: str
) -> None:
    client, _ = api_env
    created = (await client.post("/api/hosts", json={"name": "valid", "address": "1.1.1.1"})).json()
    response = await client.post(endpoint, json={"host_id": created["id"], "group_name": "   "})
    assert response.status_code == 422


async def test_history_rejects_inverted_since_until_range_with_422(
    api_env: tuple[AsyncClient, Store],
) -> None:
    client, _ = api_env
    created = (await client.post("/api/hosts", json={"name": "valid", "address": "1.1.1.1"})).json()
    response = await client.get(
        f"/api/hosts/{created['id']}/history",
        params={"since": "2026-06-10T00:00:00Z", "until": "2026-06-01T00:00:00Z"},
    )
    assert response.status_code == 422


async def test_list_suggestions_skips_malformed_stored_cidr_instead_of_500(
    api_env: tuple[AsyncClient, Store],
) -> None:
    client, store = api_env
    await client.post("/api/hosts", json={"name": "h1", "address": "10.0.0.5", "group_name": "default"})
    await client.post("/api/hosts", json={"name": "h2", "address": "192.0.2.1", "group_name": "other"})
    async with store._conn() as db:
        await db.execute(
            "INSERT INTO group_cidrs (group_name, cidr) VALUES (?, ?)",
            ("other", "not-a-valid-cidr"),
        )
        await db.commit()
    response = await client.get("/api/suggestions")
    assert response.status_code == 200
    assert response.json() == []
