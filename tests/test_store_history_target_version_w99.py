"""Regression tests for Store.history target_version validation (W99)."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping.store import Sample, Store


@pytest.mark.asyncio
async def test_history_rejects_invalid_target_version(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1")
        await store.enqueue_sample(
            Sample(host.id, "2026-01-01T00:00:00.000000Z", 12.5, True, None, target_version=1)
        )
        await store._flush_now()

        for bad in (0, -1, True, False, "1", "", 1.5):
            with pytest.raises(ValueError, match="target_version must be a positive integer"):
                await store.history(host.id, target_version=bad)  # type: ignore[arg-type]
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_history_accepts_none_and_positive_int_target_version(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1")
        await store.enqueue_sample(
            Sample(host.id, "2026-01-01T00:00:00.000000Z", 12.5, True, None, target_version=1)
        )
        await store._flush_now()

        default_rows = await store.history(host.id)
        assert len(default_rows) == 1
        assert default_rows[0]["target_version"] == 1

        none_rows = await store.history(host.id, target_version=None)
        assert len(none_rows) == 1
        assert none_rows[0]["target_version"] == 1

        explicit_rows = await store.history(host.id, target_version=1)
        assert len(explicit_rows) == 1
        assert explicit_rows[0]["target_version"] == 1
    finally:
        await store.close()
