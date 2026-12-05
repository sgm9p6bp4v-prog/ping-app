"""Hardening tests for netping.ws.WebSocketHub serialization and lifecycle guards."""

from __future__ import annotations

import pytest
from starlette.websockets import WebSocketState

from netping.ws import WebSocketHub


class _FakeWS:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.client_state = WebSocketState.DISCONNECTED

    async def accept(self) -> None:
        pass

    async def send_text(self, payload: str) -> None:
        self.sent.append(payload)

    async def close(self, code: int = 1000) -> None:
        pass


@pytest.mark.parametrize(
    "bad_message",
    [
        {"rtt_ms": float("nan")},
        {"rtt_ms": float("inf")},
        {"rtt_ms": float("-inf")},
        "not-a-dict",
    ],
)
async def test_broadcast_rejects_non_finite_and_non_dict_messages(bad_message) -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    await hub.connect(ws)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        await hub.broadcast(bad_message)

    assert ws.sent == []


@pytest.mark.parametrize(
    "bad_message",
    [
        {"rtt_ms": float("nan")},
        {"rtt_ms": float("inf")},
        "not-a-dict",
    ],
)
async def test_snapshot_to_rejects_non_finite_and_non_dict_messages(bad_message) -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    await hub.connect(ws)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        await hub.snapshot_to(ws, [bad_message])  # type: ignore[arg-type]

    assert ws.sent == []


async def test_connect_sets_previous_closed_event_on_duplicate_ws() -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    first_closed = await hub.connect(ws)  # type: ignore[arg-type]
    second_closed = await hub.connect(ws)  # type: ignore[arg-type]

    assert first_closed.is_set() is True
    assert second_closed.is_set() is False
    assert len(hub) == 1


@pytest.mark.parametrize("bad_code", [999, 5000, True, "1000"])
async def test_disconnect_rejects_invalid_close_code(bad_code) -> None:
    hub = WebSocketHub()
    ws = _FakeWS()
    await hub.connect(ws)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="code"):
        await hub.disconnect(ws, code=bad_code)  # type: ignore[arg-type]
