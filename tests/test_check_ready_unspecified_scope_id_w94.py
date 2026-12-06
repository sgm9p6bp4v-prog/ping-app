"""Regression tests for scoped unspecified IPv6 addresses in netping.check_ready."""

from __future__ import annotations

import unittest

from netping import check_ready


class TestReadinessHostScopedUnspecified(unittest.TestCase):
    def test_rejects_scoped_unspecified_ipv6(self) -> None:
        for bad_host in ("::%eth0", "::%1", "::1%eth0"):
            with self.subTest(bad_host=bad_host):
                with self.assertRaisesRegex(ValueError, "explicit non-loopback"):
                    check_ready.readiness_host(bad_host)

    def test_rejects_non_loopback_ip(self) -> None:
        with self.assertRaisesRegex(ValueError, "explicit non-loopback"):
            check_ready.readiness_host("192.0.2.1")

    def test_valid_unspecified_and_loopback_unchanged(self) -> None:
        self.assertEqual(check_ready.readiness_host("0.0.0.0"), "127.0.0.1")
        self.assertEqual(check_ready.readiness_host("::"), "[::1]")
        self.assertEqual(check_ready.readiness_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(check_ready.readiness_host("::1"), "[::1]")
        self.assertEqual(check_ready.readiness_host("localhost"), "localhost")


if __name__ == "__main__":
    unittest.main()
