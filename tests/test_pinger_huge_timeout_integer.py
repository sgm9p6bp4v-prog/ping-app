import sqlite3
import sys
import types
import unittest
from unittest.mock import patch


class HugeTimeoutIntegerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The isolated lane has no installed runtime dependencies. The tested
        # paths do not use SQLite; provide only import-time symbols.
        aiosqlite = types.ModuleType("aiosqlite")
        aiosqlite.Connection = object
        aiosqlite.Row = sqlite3.Row
        module_patch = patch.dict(sys.modules, {"aiosqlite": aiosqlite})
        module_patch.start()
        cls.addClassCleanup(module_patch.stop)

        from netping.pinger import PingScheduler, build_ping_command

        cls.PingScheduler = PingScheduler
        cls.build_ping_command = staticmethod(build_ping_command)

    def test_command_builder_uses_documented_validation_error(self):
        with self.assertRaisesRegex(
            ValueError, r"timeout_s must be a finite number in \(0, 300\]"
        ):
            self.build_ping_command("8.8.8.8", timeout_s=10**1000)

    def test_scheduler_uses_documented_validation_error(self):
        with self.assertRaisesRegex(
            ValueError, r"timeout_s must be a finite number in \(0, 300\]"
        ):
            self.PingScheduler(object(), timeout_s=10**1000)

    def test_valid_integer_timeout_remains_supported(self):
        self.assertIn("-W", self.build_ping_command("8.8.8.8", timeout_s=2))


if __name__ == "__main__":
    unittest.main()
