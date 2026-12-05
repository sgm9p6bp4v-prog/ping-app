"""Hardening tests for Store parameter, query-bound, and retention-purge validation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from netping.store import Event, HostCapacityError, Sample, Store, utcnow_iso


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    s = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await s.open()
    yield s
    await s.close()


@pytest.mark.parametrize(
    "bad_interval",
    [0, 0.0, -0.5, float("nan"), float("inf"), float("-inf"), True, False, "0.5"],
)
def test_store_init_rejects_invalid_flush_interval_s(
    tmp_path: Path, bad_interval: Any
) -> None:
    with pytest.raises(ValueError, match="flush_interval_s"):
        Store(tmp_path / "ping.db", flush_interval_s=bad_interval)


@pytest.mark.parametrize("bad_batch", [True, 1.5, "10"])
def test_store_init_rejects_invalid_flush_max_batch(
    tmp_path: Path, bad_batch: Any
) -> None:
    with pytest.raises(ValueError, match="flush_max_batch"):
        Store(tmp_path / "ping.db", flush_max_batch=bad_batch)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_interval",
    [0, 0.0, -1.0, float("nan"), float("inf"), float("-inf"), True, False, "1.0"],
)
async def test_create_host_rejects_invalid_interval_s(
    store: Store, bad_interval: Any
) -> None:
    with pytest.raises(ValueError, match="interval_s"):
        await store.create_host(name="dns", address="1.1.1.1", interval_s=bad_interval)
    assert await store.list_hosts() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_max", [0, -1, True, False, 1.5, "5"])
async def test_create_host_rejects_invalid_max_hosts(
    store: Store, bad_max: Any
) -> None:
    with pytest.raises(ValueError, match="max_hosts") as exc_info:
        await store.create_host(name="dns", address="1.1.1.1", max_hosts=bad_max)
    assert not isinstance(exc_info.value, HostCapacityError)
    assert await store.list_hosts() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_interval",
    [0, 0.0, -1.0, float("nan"), float("inf"), float("-inf"), True, False, "1.0"],
)
async def test_update_host_rejects_invalid_interval_s(
    store: Store, bad_interval: Any
) -> None:
    host = await store.create_host(name="dns", address="1.1.1.1", interval_s=1.0)
    with pytest.raises(ValueError, match="interval_s"):
        await store.update_host(host.id, interval_s=bad_interval)
    stored = await store.get_host(host.id)
    assert stored is not None
    assert stored.interval_s == 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_limit", [0, -1, -10, True, False, 1.5, "10"])
async def test_history_rejects_invalid_limit(store: Store, bad_limit: Any) -> None:
    host = await store.create_host(name="dns", address="1.1.1.1")
    await store.enqueue_sample(
        Sample(host_id=host.id, ts=utcnow_iso(), rtt_ms=1.0, success=True, error=None)
    )
    await store.enqueue_sample(
        Sample(host_id=host.id, ts=utcnow_iso(), rtt_ms=2.0, success=True, error=None)
    )
    await store._flush_now()
    with pytest.raises(ValueError, match="limit"):
        await store.history(host.id, limit=bad_limit)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_limit", [0, -1, -10, True, False, 1.5, "10"])
async def test_events_rejects_invalid_limit(store: Store, bad_limit: Any) -> None:
    host = await store.create_host(name="dns", address="1.1.1.1")
    await store.enqueue_event(
        Event(host_id=host.id, ts=utcnow_iso(), type="outage_start", message=None)
    )
    await store._flush_now()
    with pytest.raises(ValueError, match="limit"):
        await store.events(host.id, limit=bad_limit)


@pytest.mark.asyncio
async def test_history_rejects_inverted_since_until_window(store: Store) -> None:
    host = await store.create_host(name="dns", address="1.1.1.1")
    now = datetime.now(UTC)
    later = now + timedelta(minutes=10)
    with pytest.raises(ValueError, match="since"):
        await store.history(host.id, since=later, until=now)
    with pytest.raises(ValueError, match="since"):
        await store.history(
            host.id,
            since=later.replace(tzinfo=None),
            until=now.replace(tzinfo=None),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_days", [0, -1, -365, True, False, 1.5, "7"])
async def test_purge_rejects_invalid_retention_days_and_preserves_data(
    store: Store, bad_days: Any
) -> None:
    host = await store.create_host(name="dns", address="1.1.1.1")
    fresh = utcnow_iso()
    await store.enqueue_sample(
        Sample(host_id=host.id, ts=fresh, rtt_ms=1.0, success=True, error=None)
    )
    await store.enqueue_event(
        Event(host_id=host.id, ts=fresh, type="outage_start", message=None)
    )
    await store._flush_now()

    with pytest.raises(ValueError, match="sample_days"):
        await store.purge(sample_days=bad_days, event_days=7)
    with pytest.raises(ValueError, match="event_days"):
        await store.purge(sample_days=7, event_days=bad_days)

    assert len(await store.history(host.id)) == 1
    assert len(await store.events(host.id)) == 1
