"""Regression tests for Store.purge() datetime/timedelta overflow on large retention days."""

from __future__ import annotations

import contextlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


@contextlib.contextmanager
def _import_store_class():
    try:
        from netping.store import Store

        yield Store
        return
    except ModuleNotFoundError as exc:
        if exc.name != "aiosqlite":
            raise

    stub = types.ModuleType("aiosqlite")
    stub.Connection = object
    stub.Row = object
    with patch.dict(sys.modules, {"aiosqlite": stub}):
        from netping.store import Store

        yield Store


class TestStorePurgeOverflow(unittest.IsolatedAsyncioTestCase):
    async def test_purge_clamps_date_underflow_and_timedelta_overflow(self) -> None:
        with _import_store_class() as Store:
            store = Store(Path(":memory:"))
            purge_table = AsyncMock(return_value=0)
            with patch.object(store, "_purge_table", purge_table):
                # 1_000_000 days fits in timedelta but underflows datetime.min;
                # 1_000_000_000 days overflows timedelta(days=...) directly.
                result = await store.purge(sample_days=1_000_000, event_days=1_000_000_000)

            self.assertEqual(result, (0, 0))
            self.assertEqual(
                purge_table.await_args_list[0].args,
                ("samples", "0001-01-01T00:00:00.000000Z"),
            )
            self.assertEqual(
                purge_table.await_args_list[1].args,
                ("events", "0001-01-01T00:00:00.000000Z"),
            )

    async def test_purge_preserves_normal_retention_cutoff(self) -> None:
        with _import_store_class() as Store:
            store = Store(Path(":memory:"))
            purge_table = AsyncMock(side_effect=[3, 1])
            with patch.object(store, "_purge_table", purge_table):
                result = await store.purge(sample_days=7, event_days=30)

            self.assertEqual(result, (3, 1))
            sample_table, sample_cutoff = purge_table.await_args_list[0].args
            event_table, event_cutoff = purge_table.await_args_list[1].args
            self.assertEqual(sample_table, "samples")
            self.assertEqual(event_table, "events")
            self.assertGreater(sample_cutoff, event_cutoff)
            self.assertNotEqual(sample_cutoff, "0001-01-01T00:00:00.000000Z")
            self.assertNotEqual(event_cutoff, "0001-01-01T00:00:00.000000Z")


if __name__ == "__main__":
    unittest.main()
