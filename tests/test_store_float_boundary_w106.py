"""Regression coverage for oversized integer validation in Store."""

from __future__ import annotations

import sys
import types
import unittest
import math

# Store only needs aiosqlite at runtime for database operations. Stub the
# optional database package so this focused validation test runs offline.
sys.modules.setdefault("aiosqlite", types.ModuleType("aiosqlite"))

from netping.store import _validate_positive_float  # noqa: E402


class PositiveFloatBoundaryTests(unittest.TestCase):
    def test_oversized_integer_is_rejected_as_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "interval_s"):
            _validate_positive_float(10**10000, "interval_s")

    def test_valid_integer_and_float_keep_numeric_value(self) -> None:
        self.assertEqual(_validate_positive_float(1, "interval_s"), 1.0)
        self.assertEqual(_validate_positive_float(0.25, "interval_s"), 0.25)

    def test_none_and_empty_string_are_rejected(self) -> None:
        for value in (None, "", True, False, 0, -1, math.nan, math.inf):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "interval_s"):
                    _validate_positive_float(value, "interval_s")


if __name__ == "__main__":
    unittest.main()
