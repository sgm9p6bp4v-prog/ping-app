"""Full-origin WebSocket handshake checks for the local dashboard."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from netping.app import create_app
from netping.config import reset_settings


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("PING_DB_PATH", str(tmp_path / "ping.db"))
    reset_settings()  # drop cached singleton so the env override is seen
    with TestClient(
        create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234)
    ) as c:
        yield c
    reset_settings()


def test_ws_allows_same_origin(client: TestClient) -> None:
    with client.websocket_connect(
        "ws://127.0.0.1/ws", headers={"Origin": "http://127.0.0.1"}
    ) as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_ws_allows_absent_origin(client: TestClient) -> None:
    # Non-browser clients (curl, LAN tooling) do not send Origin — keep them.
    with client.websocket_connect("ws://127.0.0.1/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_ws_rejects_cross_origin(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        "ws://127.0.0.1/ws", headers={"Origin": "http://evil.example"}
    ) as ws:
        ws.receive_json()


def test_ws_rejects_cross_origin_same_scheme_other_host(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        "ws://127.0.0.1/ws", headers={"Origin": "http://127.0.0.1.attacker.example"}
    ) as ws:
        ws.receive_json()


def test_wildcard_cors_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PING_CORS_ORIGINS", '["*"]')
    reset_settings()
    try:
        with pytest.raises(ValidationError, match="explicit HTTP"):
            create_app()
    finally:
        reset_settings()


def test_ws_rejects_same_host_on_other_port(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        "ws://127.0.0.1/ws", headers={"Origin": "http://127.0.0.1:8080"}
    ) as ws:
        ws.receive_json()
