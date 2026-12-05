"""Regression tests for WebSocketHub.snapshot_to upfront message validation."""

from __future__ import annotations

import json

import pytest
from starlette.websockets import WebSocketState

from netping.ws import WebSocketHub


class _FakeWS:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.client_state = WebSocketState.CONNECTED

    async def accept(self) -> None:
        pass

    async def send_text(self, payload: str) -> None:
        self.sent.append(payload)

    async def close(self, code: int = 1000) -> None:
        self.client_state = WebSocketState.DISCONNECTED


async def test_snapshot_to_happy_path_sends_all_valid_messages() -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    await hub.connect(ws)  # type: ignore[arg-type]

    ok = await hub.snapshot_to(
        ws,  # type: ignore[arg-type]
        [{"type": "snapshot", "hosts": [{"id": 1}]}, {"type": "monitoring_state", "active": True}],
    )

    assert ok is True
    assert [json.loads(item)["type"] for item in ws.sent] == ["snapshot", "monitoring_state"]


@pytest.mark.parametrize(
    "bad_second_message",
    [
        {"type": "sample", "rtt_ms": float("nan")},
        {"type": "sample", "rtt_ms": float("inf")},
        "not-a-dict",
    ],
)
async def test_snapshot_to_validates_all_messages_before_sending_any(
    bad_second_message: object,
) -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    await hub.connect(ws)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        await hub.snapshot_to(
            ws,  # type: ignore[arg-type]
            [{"type": "snapshot", "hosts": []}, bad_second_message],  # type: ignore[list-item]
        )

    assert ws.sent == []
