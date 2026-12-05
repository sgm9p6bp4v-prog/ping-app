"""FastAPI app factory + lifespan.

Owns the singletons: ``Store``, ``WebSocketHub``, ``PingScheduler``. The
static SPA (built later in Sprint 3) is mounted at ``/`` from
``static/`` if that directory exists; for Sprint 2 the API is the only
public surface.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from anyio import CancelScope, create_task_group
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from .access import AccessBoundary
from .api import refresh_network, router as api_router
from .config import get_settings
from .monitoring import MonitoringController
from .pinger import PingScheduler
from .store import Store
from .ws import WebSocketHub

# Cheap CSRF defence: every browser fetch() sets X-Requested-With
# (the front-end api.js does — see static/js/api.js). A <form> POST from a
# malicious LAN page cannot set custom headers cross-origin, so requiring this
# header on writes blocks the simplest CSRF vector without needing auth.
# Final audit C1.
WRITE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}


class CSRFGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        normalized_path = "/" + request.url.path.lstrip("/")
        if (
            request.method.upper() in WRITE_METHODS
            and (normalized_path == "/api" or normalized_path.startswith("/api/"))
            and request.headers.getlist("x-requested-with") != ["fetch"]
        ):
            return JSONResponse(
                status_code=403, content={"detail": "missing X-Requested-With: fetch"}
            )
        return await call_next(request)

class NoCacheStaticFiles(StaticFiles):
    """StaticFiles that forces revalidation on every request.

    ES-module imports are unversioned (cache busting happens only on the entry
    point), so a heuristically cached submodule can survive an upgrade and mix
    frontend versions. ``no-cache`` keeps ETag/Last-Modified revalidation —
    cheap 304s on a LAN — instead of serving stale files from browser cache.
    """

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


log = logging.getLogger("netping")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    store = Store(
        settings.db_path,
        flush_interval_s=settings.write_flush_interval_s,
        flush_max_batch=settings.write_flush_max_batch,
    )
    await store.open()
    hub = WebSocketHub()
    scheduler = PingScheduler(
        store,
        max_concurrent=settings.max_concurrent_pings,
        timeout_s=settings.ping_timeout_s,
        broadcaster=hub.broadcast,
    )
    # Pinger is NOT started here — boots PAUSED. Operator presses START in
    # the UI; MonitoringController handles the 30-min auto-stop timer.
    monitoring = MonitoringController(
        scheduler, hub, duration_s=settings.monitoring_duration_s
    )
    app.state.store = store
    app.state.hub = hub
    app.state.scheduler = scheduler
    app.state.monitoring = monitoring
    app.state.network_lock = asyncio.Lock()
    app.state.network_checked_at = 0.0
    app.state.network_snapshot = None
    await refresh_network(app)
    store.start_writer()

    async def verify_binding(since: float) -> None:
        await refresh_network(app, checked_after=since)

    scheduler.check_binding = verify_binding
    # Reconcile lock is created here (not lazily in the API handler) so two
    # concurrent first-requests cannot race-create two separate locks.
    app.state.reconcile_lock = asyncio.Lock()
    # background retention purge
    purge_task = asyncio.create_task(
        _purge_loop(store, settings.sample_retention_days, settings.event_retention_days),
        name="retention-purge",
    )
    network_task = asyncio.create_task(_network_loop(app), name="network-interface-refresh")
    try:
        yield
    finally:
        purge_task.cancel()
        network_task.cancel()
        # Await the cancelled task so a mid-purge DELETE finishes/unwinds
        # before the store is closed underneath it (audit fix).
        with contextlib.suppress(asyncio.CancelledError):
            await purge_task
        with contextlib.suppress(asyncio.CancelledError):
            await network_task
        await monitoring.shutdown()
        await store.close()


async def _network_loop(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(5)
        try:
            await refresh_network(app)
        except Exception:
            log.exception("network interface refresh failed")


def _read_release_id(path: Path) -> str:
    if not isinstance(path, Path):
        return "source"
    try:
        if path.is_symlink() or not path.is_file():
            return "source"
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "source"
    value = raw.strip()
    if not value or len(value) > 128 or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return "source"
    return value


async def _purge_loop(store: Store, sample_days: int, event_days: int) -> None:
    if isinstance(sample_days, bool) or not isinstance(sample_days, int) or sample_days < 1:
        raise ValueError("sample_days must be a positive integer")
    if isinstance(event_days, bool) or not isinstance(event_days, int) or event_days < 1:
        raise ValueError("event_days must be a positive integer")
    while True:
        try:
            await asyncio.sleep(3600)  # once per hour
            await store.purge(sample_days=sample_days, event_days=event_days)
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("retention purge failed; continuing")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="ping.me Dashboard", version="0.0.1", lifespan=lifespan)
    app.add_middleware(CSRFGuardMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["X-Requested-With", "Content-Type"],
    )
    app.include_router(api_router)

    app.add_middleware(
        AccessBoundary,
        proxy_token=settings.proxy_token.get_secret_value() if settings.proxy_token else None,
        origins=settings.cors_origins,
    )

    release_file = Path(__file__).resolve().parents[2] / "release-id"
    release = _read_release_id(release_file)

    @app.get("/healthz", include_in_schema=False)
    async def health() -> JSONResponse:
        store = getattr(app.state, "store", None)
        ready = store is not None and store.writer_healthy()
        return JSONResponse(
            {"status": "ok" if ready else "not_ready", "release": release,
             "writer": store.writer_status() if store is not None else None},
            status_code=200 if ready else 503,
        )

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        hub: WebSocketHub = app.state.hub
        closed = await hub.connect(ws)

        try:
            # send snapshot of current hosts so reconnecting clients get state
            store: Store = app.state.store
            hosts = await store.list_hosts()
            if not await hub.snapshot_to(ws, [{"type": "snapshot", "hosts": [h.to_dict() for h in hosts]}]):
                return
            async with create_task_group() as tasks:
                async def stop_reading_when_closed() -> None:
                    await closed.wait()
                    tasks.cancel_scope.cancel()

                tasks.start_soon(stop_reading_when_closed)
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass
                tasks.cancel_scope.cancel()
        finally:
            with CancelScope(shield=True):
                await hub.disconnect(ws)

    static_dir = Path(__file__).resolve().parent.parent.parent / "static"
    if static_dir.is_dir():
        app.mount("/", NoCacheStaticFiles(directory=static_dir, html=True), name="static")

    return app


app = create_app()
