from __future__ import annotations

import unittest

from netping.parser import parse_ping_output


class ItalianUnixPingOutputTests(unittest.TestCase):
    def test_linux_italian_reply_parses_latency(self) -> None:
        result = parse_ping_output(
            "64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 tempo=12.3 ms\n", "Linux"
        )

        self.assertEqual(result, {"rtt_ms": 12.3, "success": True, "error": None})

    def test_unix_empty_output_remains_no_response(self) -> None:
        result = parse_ping_output("", "Darwin")

        self.assertEqual(result, {"rtt_ms": None, "success": False, "error": "No response"})

    def test_unix_english_reply_remains_supported(self) -> None:
        result = parse_ping_output("64 bytes from 192.0.2.1: time=12.3 ms\n", "Linux")

        self.assertEqual(result, {"rtt_ms": 12.3, "success": True, "error": None})


if __name__ == "__main__":
    unittest.main()
