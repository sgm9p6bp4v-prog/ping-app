from __future__ import annotations

import ast
import asyncio
import math
import unittest
from pathlib import Path
from types import SimpleNamespace


SOURCE = Path(__file__).parents[1] / "src/netping/monitoring.py"


def load_controller_init():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    controller = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "MonitoringController"
    )
    init = next(
        node for node in controller.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    module = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            init,
        ],
        type_ignores=[],
    )
    namespace = {
        "_MAX_DURATION_S": 86400 * 365,
        "asyncio": asyncio,
        "math": math,
    }
    exec(compile(ast.fix_missing_locations(module), str(SOURCE), "exec"), namespace)

    class Controller:
        note_sample = lambda self, host_id: None
        can_sample = lambda self, host_id: True

    Controller.__init__ = namespace["__init__"]
    return Controller


class MonitoringDurationIntegerOverflowTests(unittest.TestCase):
    def test_huge_integer_duration_is_rejected_with_value_error(self) -> None:
        controller_type = load_controller_init()
        with self.assertRaisesRegex(ValueError, "duration_s must be a finite positive number"):
            controller_type(None, None, duration_s=10**1000)

    def test_valid_integer_and_float_durations_are_accepted(self) -> None:
        controller_type = load_controller_init()
        for duration in (1, 1800.5):
            controller = controller_type(SimpleNamespace(), None, duration_s=duration)
            self.assertEqual(controller.duration_s, duration)

    def test_none_and_boolean_durations_are_rejected(self) -> None:
        controller_type = load_controller_init()
        for duration in (None, True):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    controller_type(SimpleNamespace(), None, duration_s=duration)


if __name__ == "__main__":
    unittest.main()
