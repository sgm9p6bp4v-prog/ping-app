import unittest

from netping.parser import parse_ping_output


class WindowsGermanRttRegressionTest(unittest.TestCase):
    def test_german_time_label_parses_success_and_rtt(self):
        self.assertEqual(
            parse_ping_output(
                "Antwort von 8.8.8.8: Bytes=32 Zeit=14ms TTL=118\n", "Windows"
            ),
            {"rtt_ms": 14.0, "success": True, "error": None},
        )

    def test_existing_english_and_italian_labels_remain_supported(self):
        self.assertEqual(
            parse_ping_output("Reply from 8.8.8.8: bytes=32 time=14ms TTL=118", "Windows"),
            {"rtt_ms": 14.0, "success": True, "error": None},
        )
        self.assertEqual(
            parse_ping_output("Risposta da 8.8.8.8: byte=32 tempo=14ms TTL=118", "Windows"),
            {"rtt_ms": 14.0, "success": True, "error": None},
        )


if __name__ == "__main__":
    unittest.main()
