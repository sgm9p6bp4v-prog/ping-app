"""Readiness is based on the oldest row still waiting for a commit."""

import asyncio
import sqlite3
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from netping import store as store_module
from netping.app import create_app
from netping.store import Event, Sample, Store, utcnow_iso


@pytest.fixture
async def writer(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(store_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    store = Store(tmp_path / "age.db", flush_interval_s=60, flush_max_batch=1)
    await store.open()
    host = await store.create_host(name="fixture", address="192.0.2.1")
    store.start_writer()
    await asyncio.sleep(0)  # The writer waits before any rows are enqueued.
    try:
        yield store, clock, host.id
    finally:
        await store.close()


def sample(host_id, number):
    return Sample(host_id=host_id, ts=utcnow_iso(), rtt_ms=float(number), success=True, error=None)


async def test_partial_flush_blocks_readiness_until_all_old_rows_are_written(writer):
    store, clock, host_id = writer
    await store.enqueue_sample(sample(host_id, 1))
    await store.enqueue_sample(sample(host_id, 2))
    clock.now = 240.0
    await store.enqueue_sample(sample(host_id, 3))
    clock.now = 241.0

    app = create_app()
    app.state.store = store
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("127.0.0.1", 44000)),
        base_url="http://127.0.0.1",
    ) as client:
        assert (await client.get("/healthz")).status_code == 503
        await store._flush_now()
        response = await client.get("/healthz")
        assert response.json()["writer"]["backlog"] == 2
        assert response.status_code == 503

        await store._flush_now()
        response = await client.get("/healthz")
        assert response.json()["writer"]["backlog"] == 1
        assert response.status_code == 200

        await store._flush_now()
        assert (await client.get("/healthz")).json()["writer"]["backlog"] == 0


async def test_inflight_event_recovers_with_original_age_after_db_error(writer, monkeypatch):
    store, clock, host_id = writer
    await store.enqueue_event(Event(host_id=host_id, ts=utcnow_iso(), type="outage_start", message=None))
    clock.now = 241.0
    await store.enqueue_sample(sample(host_id, 1))
    await store._flush_now()  # Samples are first in the size-one alternation.
    await store.enqueue_sample(sample(host_id, 2))

    async def fail_events(_db, _events):
        raise sqlite3.OperationalError("synthetic busy database")

    with monkeypatch.context() as failure:
        failure.setattr(Store, "_insert_events", staticmethod(fail_events))
        await store._flush_now()
    assert store.writer_status()["backlog"] == 2
    assert not store.writer_healthy()
    await store.enqueue_sample(sample(host_id, 3))

    await store._flush_now()  # A young sample succeeds; the requeued event is still old.
    assert store.writer_status()["backlog"] == 2
    assert not store.writer_healthy()

    insert_events = Store._insert_events

    async def check_inflight(db, events):
        assert store.writer_status()["backlog"] == 2
        assert not store.writer_healthy()  # Remove from queue only after the commit.
        await insert_events(db, events)

    monkeypatch.setattr(Store, "_insert_events", staticmethod(check_inflight))
    await store._flush_now()
    assert len(await store.events()) == 1
    assert store.writer_status()["backlog"] == 1
    assert store.writer_healthy()
