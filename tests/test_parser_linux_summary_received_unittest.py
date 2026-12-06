from __future__ import annotations

import unittest

from netping.parser import parse_ping_output


class LinuxSummaryReceivedTest(unittest.TestCase):
    def test_iputils_summary_without_rtt_line_is_success(self) -> None:
        output = "1 packets transmitted, 1 received, 0% packet loss, time 0ms\n"
        self.assertEqual(
            parse_ping_output(output, "Linux"),
            {"rtt_ms": None, "success": True, "error": None},
        )


if __name__ == "__main__":
    unittest.main()
