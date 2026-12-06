import sqlite3
import sys
import types
import unittest

# The isolated lane has no installed runtime dependencies. The tested paths do
# not use SQLite; provide only the symbols needed to import the module.
aiosqlite = types.ModuleType("aiosqlite")
aiosqlite.Connection = object
aiosqlite.Row = sqlite3.Row
sys.modules.setdefault("aiosqlite", aiosqlite)

from netping.pinger import PingScheduler, build_ping_command


class HugeTimeoutIntegerTests(unittest.TestCase):
    def test_command_builder_uses_documented_validation_error(self):
        with self.assertRaisesRegex(
            ValueError, r"timeout_s must be a finite number in \(0, 300\]"
        ):
            build_ping_command("8.8.8.8", timeout_s=10**1000)

    def test_scheduler_uses_documented_validation_error(self):
        with self.assertRaisesRegex(
            ValueError, r"timeout_s must be a finite number in \(0, 300\]"
        ):
            PingScheduler(object(), timeout_s=10**1000)

    def test_valid_integer_timeout_remains_supported(self):
        self.assertIn("-W", build_ping_command("8.8.8.8", timeout_s=2))


if __name__ == "__main__":
    unittest.main()
