"""Hardening tests for netping.app.CSRFGuardMiddleware."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from netping.app import CSRFGuardMiddleware


def _make_csrf_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(CSRFGuardMiddleware)

    @app.api_route("/api", methods=["POST", "PUT", "PATCH", "DELETE"])
    async def api_root():
        return JSONResponse({"ok": True})

    @app.api_route("/api/items", methods=["POST", "PUT", "PATCH", "DELETE"])
    async def api_items():
        return JSONResponse({"ok": True})

    return app


async def _call_asgi(app, *, method: str, path: str, headers: list[tuple[bytes, bytes]] | None = None) -> int:
    status_code = 0

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    await app(scope, receive, send)
    return status_code


@pytest.mark.parametrize(
    "raw_headers",
    [
        [(b"x-requested-with", b"fetch"), (b"x-requested-with", b"evil")],
        [(b"x-requested-with", b"fetch"), (b"x-requested-with", b"fetch")],
    ],
)
async def test_csrf_guard_rejects_duplicate_x_requested_with_headers(
    raw_headers: list[tuple[bytes, bytes]],
) -> None:
    app = _make_csrf_app()
    status = await _call_asgi(app, method="POST", path="/api/items", headers=raw_headers)
    assert status == 403


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
async def test_csrf_guard_rejects_lowercase_write_methods(method: str) -> None:
    app = _make_csrf_app()
    status = await _call_asgi(app, method=method, path="/api/items", headers=[])
    assert status == 403


@pytest.mark.parametrize("path", ["/api", "//api/items"])
async def test_csrf_guard_protects_exact_api_path_and_multi_slash_prefix(path: str) -> None:
    app = _make_csrf_app()
    status = await _call_asgi(app, method="POST", path=path, headers=[])
    assert status == 403
