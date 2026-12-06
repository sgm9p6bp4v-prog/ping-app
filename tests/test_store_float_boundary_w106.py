"""Regression coverage for oversized integer validation in Store."""

from __future__ import annotations

import sys
import types
import unittest
import math
from unittest.mock import patch



class PositiveFloatBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # This validation test does not use database operations; provide the
        # optional package only while importing Store in the isolated lane.
        aiosqlite = types.ModuleType("aiosqlite")
        module_patch = patch.dict(sys.modules, {"aiosqlite": aiosqlite})
        module_patch.start()
        cls.addClassCleanup(module_patch.stop)

        from netping.store import _validate_positive_float

        cls.validate_positive_float = staticmethod(_validate_positive_float)

    def test_oversized_integer_is_rejected_as_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "interval_s"):
            self.validate_positive_float(10**10000, "interval_s")

    def test_valid_integer_and_float_keep_numeric_value(self) -> None:
        self.assertEqual(self.validate_positive_float(1, "interval_s"), 1.0)
        self.assertEqual(self.validate_positive_float(0.25, "interval_s"), 0.25)

    def test_none_and_empty_string_are_rejected(self) -> None:
        for value in (None, "", True, False, 0, -1, math.nan, math.inf):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "interval_s"):
                    self.validate_positive_float(value, "interval_s")


if __name__ == "__main__":
    unittest.main()
