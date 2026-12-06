"""Boundary regression tests for Store's timestamp query formatter."""

from __future__ import annotations

import ast
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path


STORE_SOURCE = Path(__file__).parents[1] / "src/netping/store.py"


def load_query_ts():
    tree = ast.parse(STORE_SOURCE.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_query_ts"
    )
    namespace = {"datetime": datetime, "UTC": UTC, "timedelta": timedelta}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(STORE_SOURCE), "exec"), namespace)
    return namespace["_query_ts"]


class QueryTimestampBoundaryTests(unittest.TestCase):
    def test_minimum_local_time_with_positive_offset_does_not_overflow(self) -> None:
        query_ts = load_query_ts()
        value = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=14)))
        self.assertEqual(query_ts(value), "0001-01-01T00:00:00.000000Z")

    def test_maximum_local_time_with_negative_offset_does_not_overflow(self) -> None:
        query_ts = load_query_ts()
        value = datetime.max.replace(tzinfo=timezone(-timedelta(hours=12)))
        self.assertEqual(query_ts(value), "9999-12-31T23:59:59.999999Z")

    def test_ordinary_aware_and_naive_values_keep_existing_utc_format(self) -> None:
        query_ts = load_query_ts()
        value = datetime(2026, 12, 6, 12, 30, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(query_ts(value), "2026-12-06T10:30:00.000000Z")
        self.assertEqual(
            query_ts(datetime(2026, 12, 6, 10, 30)),
            "2026-12-06T10:30:00.000000Z",
        )


if __name__ == "__main__":
    unittest.main()
