"""Regression tests for leading-dash network interface names in NetworkInterfacePatch."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from netping.api import NetworkInterfacePatch, router as api_router
from netping.store import Store
from netping.ws import WebSocketHub


@pytest.mark.parametrize("bad_name", ["-eth0", "-", "--bad", "  -en0  "])
def test_network_interface_patch_rejects_leading_dash(bad_name: str) -> None:
    with pytest.raises(ValidationError):
        NetworkInterfacePatch(name=bad_name)


@pytest.mark.parametrize("bad_name", ["", "   "])
def test_network_interface_patch_still_rejects_empty_and_whitespace(bad_name: str) -> None:
    with pytest.raises(ValidationError):
        NetworkInterfacePatch(name=bad_name)


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("auto", "auto"),
        ("en0", "en0"),
        ("eth-0", "eth-0"),
        ("  Wi-Fi  ", "Wi-Fi"),
    ],
)
def test_network_interface_patch_accepts_valid_names(raw_name: str, expected: str) -> None:
    patch = NetworkInterfacePatch(name=raw_name)
    assert patch.name == expected


@pytest.mark.asyncio
async def test_patch_network_interface_endpoint_rejects_leading_dash(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    app = FastAPI()
    app.state.store = store
    app.state.hub = WebSocketHub()
    app.include_router(api_router)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.patch("/api/network/interface", json={"name": "-eth0"})
    await store.close()

    assert response.status_code == 422
