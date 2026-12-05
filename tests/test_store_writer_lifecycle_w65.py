"""Regression tests for Store writer restart after completion and close cleanup on failure."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from netping.store import Sample, Store, utcnow_iso


@pytest.mark.asyncio
async def test_writer_happy_path_flushes_sample_and_stays_single_task(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()
    host = await store.create_host(name="gw", address="192.0.2.1")

    store.start_writer()
    first_task = store._writer_task
    assert first_task is not None and not first_task.done()

    # Calling start_writer while running must keep the existing writer task.
    store.start_writer()
    assert store._writer_task is first_task

    await store.enqueue_sample(
        Sample(host_id=host.id, ts=utcnow_iso(), rtt_ms=2.5, success=True, error=None)
    )
    await store.close()

    assert store._writer_task is None
    rows = await store.history(host.id)
    assert len(rows) == 1
    assert rows[0]["rtt_ms"] == 2.5


@pytest.mark.asyncio
async def test_start_writer_restarts_after_finished_writer_task(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()

    done_task = asyncio.create_task(asyncio.sleep(0))
    await done_task
    assert done_task.done()
    store._writer_task = done_task

    store.start_writer()
    assert store._writer_task is not None
    assert store._writer_task is not done_task
    assert not store._writer_task.done()

    await store.close()


@pytest.mark.asyncio
async def test_close_clears_writer_task_when_writer_raises(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await store.open()

    async def _crashing_writer() -> None:
        raise RuntimeError("writer boom")

    store._writer_task = asyncio.create_task(_crashing_writer())
    with pytest.raises(RuntimeError, match="writer boom"):
        await store.close()

    assert store._writer_task is None
