import unittest

from netping.parser import parse_ping_output


class WindowsTimedOutRegressionTest(unittest.TestCase):
    def test_english_windows_timed_out_message_is_classified_as_timeout(self):
        result = parse_ping_output("Request timed out.\n", "Windows")
        self.assertEqual(
            result,
            {"rtt_ms": None, "success": False, "error": "Request timed out"},
        )

    def test_existing_windows_success_and_italian_timeout_are_unchanged(self):
        success = parse_ping_output(
            "Reply from 8.8.8.8: bytes=32 time=14ms TTL=118\n", "Windows"
        )
        italian_timeout = parse_ping_output("Richiesta scaduta.\n", "Windows")

        self.assertEqual(
            success,
            {"rtt_ms": 14.0, "success": True, "error": None},
        )
        self.assertEqual(
            italian_timeout,
            {"rtt_ms": None, "success": False, "error": "Request timed out"},
        )

    def test_empty_and_non_string_output_keep_existing_no_response_behavior(self):
        self.assertEqual(
            parse_ping_output("", "Windows"),
            {"rtt_ms": None, "success": False, "error": "No response"},
        )
        self.assertEqual(
            parse_ping_output(None, "Windows"),
            {"rtt_ms": None, "success": False, "error": "No response"},
        )

    def test_existing_timeout_word_and_unreachable_paths_are_unchanged(self):
        timeout = parse_ping_output("network timeout", "Windows")
        unreachable = parse_ping_output("Destination host unreachable", "Windows")
        self.assertEqual(timeout["error"], "Request timed out")
        self.assertEqual(unreachable["error"], "Host unreachable")


if __name__ == "__main__":
    unittest.main()
