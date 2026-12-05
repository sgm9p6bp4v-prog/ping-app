"""Regression tests for PingScheduler._host_loop cancellation and sample_observer accounting."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from netping.monitoring import MonitoringController
from netping.pinger import PingScheduler
from netping.store import Store
from netping.ws import WebSocketHub


@pytest.mark.asyncio
async def test_completed_ping_notifies_sample_observer_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="router", address="192.0.2.1", interval_s=0.2)
        hub = WebSocketHub()
        scheduler = PingScheduler(store, broadcaster=hub.broadcast)
        monitoring = MonitoringController(scheduler, hub)

        monkeypatch.setattr("netping.pinger.random.uniform", lambda _a, _b: 0.0)

        async def fake_ping(address: str, **_kwargs) -> dict:
            return {
                "ts": "2026-12-05T19:00:00.000000Z",
                "host": address,
                "rtt_ms": 2.5,
                "success": True,
                "error": None,
            }

        monkeypatch.setattr("netping.pinger.do_ping", fake_ping)

        await monitoring.start(packet_limit=1)
        try:
            for _ in range(50):
                if not monitoring.status()["active"]:
                    break
                await asyncio.sleep(0.02)
            assert monitoring.status()["active"] is False
        finally:
            await monitoring.shutdown()

        await store._flush_now()
        rows = await store.history(host.id)
        assert len(rows) == 1
        assert rows[0]["rtt_ms"] == 2.5
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_cancelled_in_flight_ping_does_not_notify_sample_observer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="router", address="192.0.2.1", interval_s=0.5)
        hub = WebSocketHub()
        scheduler = PingScheduler(store, broadcaster=hub.broadcast)
        monitoring = MonitoringController(scheduler, hub)

        monkeypatch.setattr("netping.pinger.random.uniform", lambda _a, _b: 0.0)

        first_started = asyncio.Event()
        second_started = asyncio.Event()
        release_second = asyncio.Event()
        calls = 0

        async def controlled_ping(address: str, **_kwargs) -> dict:
            nonlocal calls
            calls += 1
            if calls == 1:
                first_started.set()
                await asyncio.Future()  # Stay in-flight until reconcile cancels this task.
            second_started.set()
            await release_second.wait()
            return {
                "ts": "2026-12-05T19:00:01.000000Z",
                "host": address,
                "rtt_ms": 3.5,
                "success": True,
                "error": None,
            }

        monkeypatch.setattr("netping.pinger.do_ping", controlled_ping)

        await monitoring.start(packet_limit=1)
        try:
            await asyncio.wait_for(first_started.wait(), timeout=2.0)

            # Updating interval_s triggers scheduler.reconcile(), which cancels the in-flight task
            # and spawns a replacement. The cancelled attempt must NOT consume the packet limit.
            updated = await store.update_host(host.id, interval_s=0.4)
            assert updated is not None
            scheduler.reconcile([updated], disabled_groups=set())

            await asyncio.sleep(0.05)
            assert monitoring.status()["active"] is True
            assert monitoring.status()["packet_counts"][host.id] == 0

            await asyncio.wait_for(second_started.wait(), timeout=2.0)
            release_second.set()
            for _ in range(50):
                if not monitoring.status()["active"]:
                    break
                await asyncio.sleep(0.02)
            assert monitoring.status()["active"] is False
        finally:
            await monitoring.shutdown()

        await store._flush_now()
        rows = await store.history(host.id)
        assert len(rows) == 1
        assert rows[0]["rtt_ms"] == 3.5
    finally:
        await store.close()
