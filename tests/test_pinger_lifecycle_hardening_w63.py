"""Hardening tests for PingScheduler start failure, retiring-task cleanup, and outage-event retry."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from netping.pinger import OUTAGE_THRESHOLD_FAILS, PingScheduler
from netping.store import Event, Host, Store


@pytest.mark.asyncio
async def test_start_resets_is_started_when_store_fails(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    store.list_hosts = AsyncMock(side_effect=RuntimeError("db unavailable"))  # type: ignore[method-assign]
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)

    with pytest.raises(RuntimeError, match="db unavailable"):
        await sched.start()

    assert sched.is_started is False
    await store.close()


@pytest.mark.asyncio
async def test_spawn_after_retired_preserves_newer_retiring_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    h = await store.create_host(name="router", address="192.0.2.1", interval_s=1.0)
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)

    loop_entered = asyncio.Event()

    async def _fake_host_loop(_host: Host) -> None:
        loop_entered.set()
        await asyncio.sleep(60.0)

    monkeypatch.setattr(sched, "_host_loop", _fake_host_loop)

    release_old = asyncio.Event()
    release_newer = asyncio.Event()
    old_task = asyncio.create_task(release_old.wait())
    sched._retiring[h.id] = {old_task}

    sched._spawn(h)
    await asyncio.sleep(0)

    newer_task = asyncio.create_task(release_newer.wait())
    sched._retiring.setdefault(h.id, set()).add(newer_task)

    release_old.set()
    await asyncio.wait_for(loop_entered.wait(), timeout=2.0)

    assert newer_task in sched._retiring.get(h.id, set())

    release_newer.set()
    await sched.stop()
    await store.close()


@pytest.mark.asyncio
async def test_host_loop_retries_outage_start_after_transient_emit_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    h = await store.create_host(name="gw", address="192.0.2.2", interval_s=0.2)
    sched = PingScheduler(store, max_concurrent=4, timeout_s=0.5)

    emitted: list[Event] = []
    emit_calls = 0

    async def _flaky_enqueue_event(evt: Event) -> None:
        nonlocal emit_calls
        emit_calls += 1
        if emit_calls == 1:
            raise RuntimeError("transient queue error")
        emitted.append(evt)

    ping_calls = 0

    async def _failing_ping(*_args, **_kwargs) -> dict:
        nonlocal ping_calls
        ping_calls += 1
        if ping_calls > OUTAGE_THRESHOLD_FAILS + 1:
            sched._stop.set()
        return {
            "rtt_ms": None,
            "success": False,
            "error": "Request timeout",
            "ts": "2026-01-01T00:00:00.000Z",
            "host": h.address,
        }

    async def _fast_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(store, "enqueue_sample", AsyncMock())
    monkeypatch.setattr(store, "enqueue_event", _flaky_enqueue_event)
    monkeypatch.setattr("netping.pinger.do_ping", _failing_ping)
    monkeypatch.setattr("netping.pinger.asyncio.sleep", _fast_sleep)

    await asyncio.wait_for(sched._host_loop(h), timeout=2.0)

    assert len(emitted) == 1
    assert emitted[0].type == "outage_start"
    assert sched._outage_state[h.id].in_outage is True
    await store.close()
