"""Regression tests for Store.writer_healthy() after FK-orphan cleanup on deleted hosts."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping.store import Event, Sample, Store, utcnow_iso


@pytest.mark.asyncio
async def test_writer_healthy_stays_true_after_normal_flush(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    store.start_writer()
    try:
        host = await store.create_host(name="router", address="192.0.2.1")
        await store.enqueue_sample(Sample(host.id, utcnow_iso(), 1.5, True, None))
        await store._flush_now()

        assert store.writer_healthy() is True
        assert store.writer_status()["dropped"] == 0
        assert len(await store.history(host.id)) == 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_writer_healthy_stays_true_when_deleted_host_orphans_are_skipped(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=5.0)
    await store.open()
    store.start_writer()
    try:
        keeper = await store.create_host(name="keeper", address="192.0.2.1")
        doomed = await store.create_host(name="doomed", address="192.0.2.2")

        await store.enqueue_sample(Sample(keeper.id, utcnow_iso(), 2.0, True, None))
        await store.enqueue_sample(Sample(doomed.id, utcnow_iso(), 3.0, True, None))
        await store.enqueue_event(
            Event(doomed.id, utcnow_iso(), "outage_start", "failed 3x: timeout")
        )

        # Deleting a host while its samples/events are still buffered triggers the
        # FK-violation fallback in _write_batch(). Skipping those expected orphans
        # must NOT permanently degrade /healthz readiness (writer_healthy()).
        assert await store.delete_host(doomed.id) is True
        await store._flush_now()

        assert len(await store.history(keeper.id)) == 1
        assert store.writer_status()["dropped"] == 0
        assert store.writer_healthy() is True
    finally:
        await store.close()
