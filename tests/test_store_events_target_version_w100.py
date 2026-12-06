"""Regression tests for Store.events target_version validation (W100)."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping.store import Event, Store


@pytest.mark.asyncio
async def test_events_rejects_invalid_target_version(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1")
        await store.enqueue_event(
            Event(host.id, "2026-01-01T00:00:00.000000Z", "down", "host down", target_version=1)
        )
        await store._flush_now()

        for bad in (0, -1, True, False, "1", "", 1.5):
            with pytest.raises(ValueError, match="target_version must be a positive integer"):
                await store.events(host.id, target_version=bad)  # type: ignore[arg-type]
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_events_accepts_none_and_positive_int_target_version(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1")
        await store.enqueue_event(
            Event(host.id, "2026-01-01T00:00:00.000000Z", "down", "host down", target_version=1)
        )
        await store._flush_now()

        default_rows = await store.events(host.id)
        assert len(default_rows) == 1
        assert default_rows[0]["target_version"] == 1

        none_rows = await store.events(host.id, target_version=None)
        assert len(none_rows) == 1
        assert none_rows[0]["target_version"] == 1

        explicit_rows = await store.events(host.id, target_version=1)
        assert len(explicit_rows) == 1
        assert explicit_rows[0]["target_version"] == 1

        all_hosts_rows = await store.events(target_version=1)
        assert len(all_hosts_rows) == 1
        assert all_hosts_rows[0]["target_version"] == 1
    finally:
        await store.close()
