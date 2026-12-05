"""Hardening tests for MonitoringController duration bounds, stale auto-stop race, and shutdown."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from netping.monitoring import MonitoringController
from netping.pinger import PingScheduler
from netping.store import Store
from netping.ws import WebSocketHub


def _make_controller(tmp_path: Path, *, duration_s: float = 10.0) -> MonitoringController:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    hub = WebSocketHub()
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)
    return MonitoringController(sched, hub, duration_s=duration_s)


@pytest.mark.parametrize("huge_duration", [86400 * 365 + 1, 1e12, 1e15])
def test_monitoring_controller_rejects_excessive_duration_s(
    tmp_path: Path, huge_duration: Any
) -> None:
    with pytest.raises(ValueError, match="duration_s"):
        _make_controller(tmp_path, duration_s=huge_duration)


@pytest.mark.asyncio
async def test_stale_auto_stop_from_previous_run_does_not_stop_new_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    hub = WebSocketHub()
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)
    sched.start = AsyncMock()  # type: ignore[method-assign]
    sched.stop = AsyncMock()  # type: ignore[method-assign]
    ctrl = MonitoringController(sched, hub, duration_s=60.0)

    await ctrl.start()
    stale_run_id = ctrl._run_id
    # Simulate a new run having already superseded stale_run_id
    ctrl._run_id = stale_run_id + 1

    async def _instant_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr("netping.monitoring.asyncio.sleep", _instant_sleep)
    await ctrl._auto_stop(stale_run_id)  # type: ignore[call-arg]

    assert ctrl._active is True
    sched.stop.assert_not_awaited()
    await ctrl.shutdown()
    await store.close()


@pytest.mark.asyncio
async def test_shutdown_awaits_cancelled_auto_stop_task(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    hub = WebSocketHub()
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)
    sched.start = AsyncMock()  # type: ignore[method-assign]
    sched.stop = AsyncMock()  # type: ignore[method-assign]
    ctrl = MonitoringController(sched, hub, duration_s=60.0)

    await ctrl.start()
    auto_task = ctrl._auto_stop_task
    assert auto_task is not None
    await ctrl.shutdown()

    assert auto_task.done()
    await store.close()
