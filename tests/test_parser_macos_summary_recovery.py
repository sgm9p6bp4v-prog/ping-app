"""Regression tests for macOS ping summaries without an RTT line."""

from __future__ import annotations

import unittest

from netping.parser import parse_ping_output


class MacOSSummaryRecoveryTests(unittest.TestCase):
    def test_received_packet_summary_without_rtt_is_success(self) -> None:
        output = (
            "PING 8.8.8.8 (8.8.8.8): 56 data bytes\n\n"
            "--- 8.8.8.8 ping statistics ---\n"
            "1 packets transmitted, 1 packets received, 0.0% packet loss, "
            "1 packets out of wait time\n"
        )

        self.assertEqual(
            parse_ping_output(output, "Darwin"),
            {"rtt_ms": None, "success": True, "error": None},
        )

    def test_rtt_and_zero_received_summary_keep_existing_results(self) -> None:
        self.assertEqual(
            parse_ping_output("64 bytes from host: time=14.2 ms\n", "Darwin"),
            {"rtt_ms": 14.2, "success": True, "error": None},
        )
        self.assertEqual(
            parse_ping_output("1 packets transmitted, 0 packets received, 100% packet loss\n", "Darwin"),
            {"rtt_ms": None, "success": False, "error": "No response"},
        )


if __name__ == "__main__":
    unittest.main()
