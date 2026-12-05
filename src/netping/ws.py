"""WebSocket hub: fan-out for ping samples and host CRUD events.

Each connected client subscribes implicitly to all host events; per-group
filtering is performed client-side. A blocked send closes only its client
and signals that client's receive loop to finish.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Iterable
from typing import Any

from starlette.websockets import WebSocket, WebSocketState

log = logging.getLogger(__name__)

SEND_TIMEOUT = 0.25
CLOSE_TIMEOUT = 0.1


def _encode_message(message: dict[str, Any]) -> str:
    if not isinstance(message, dict):
        raise ValueError("WebSocket message must be a dict")
    return json.dumps(message, default=str, allow_nan=False)


class WebSocketHub:
    def __init__(self) -> None:
        self._clients: dict[WebSocket, asyncio.Event] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> asyncio.Event:
        await ws.accept()
        closed = asyncio.Event()
        async with self._lock:
            previous = self._clients.get(ws)
            if previous is not None:
                previous.set()
            self._clients[ws] = closed
        return closed

    async def disconnect(self, ws: WebSocket, *, code: int = 1000) -> None:
        if isinstance(code, bool) or not isinstance(code, int) or not (1000 <= code <= 4999):
            raise ValueError("WebSocket close code must be an integer between 1000 and 4999")
        async with self._lock:
            closed = self._clients.pop(ws, None)
        if closed is None:
            return
        try:
            if ws.client_state != WebSocketState.DISCONNECTED:
                with contextlib.suppress(Exception):
                    async with asyncio.timeout(CLOSE_TIMEOUT):
                        await ws.close(code=code)
        finally:
            closed.set()

    async def broadcast(self, message: dict[str, Any]) -> None:
        payload = _encode_message(message)
        async with self._lock:
            clients = list(self._clients)
        # Send to all clients concurrently with a per-client timeout so a single
        # slow socket cannot stall the fan-out (Grumpy audit Sprint 2).
        await asyncio.gather(
            *(self._send_one(ws, payload) for ws in clients), return_exceptions=True
        )

    async def _send_one(self, ws: WebSocket, payload: str) -> bool:
        try:
            async with asyncio.timeout(SEND_TIMEOUT):
                await ws.send_text(payload)
        except Exception:
            await self.disconnect(ws, code=1011)
            return False
        return True

    def __len__(self) -> int:
        return len(self._clients)

    async def snapshot_to(self, ws: WebSocket, messages: Iterable[dict[str, Any]]) -> bool:
        """Send a sequence of one-off messages to a single client (e.g. on reconnect)."""
        payloads = [_encode_message(m) for m in messages]
        for payload in payloads:
            if not await self._send_one(ws, payload):
                return False
        return True
