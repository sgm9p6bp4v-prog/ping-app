import unittest

from netping.parser import parse_ping_output


class WindowsItalianTimeoutRegressionTest(unittest.TestCase):
    def test_feminine_timeout_is_reported_as_timeout(self) -> None:
        result = parse_ping_output("Richiesta scaduta.\n", "Windows")

        self.assertEqual(
            result,
            {
                "rtt_ms": None,
                "success": False,
                "error": "Request timed out",
            },
        )

    def test_masculine_timeout_remains_reported_as_timeout(self) -> None:
        result = parse_ping_output("Richiesta scaduto.\n", "Windows")

        self.assertEqual(result["error"], "Request timed out")

    def test_valid_reply_still_parses_latency(self) -> None:
        result = parse_ping_output(
            "Risposta da 8.8.8.8: byte=32 tempo=14ms TTL=118\n", "Windows"
        )

        self.assertEqual(result["rtt_ms"], 14.0)
        self.assertTrue(result["success"])
        self.assertIsNone(result["error"])


if __name__ == "__main__":
    unittest.main()
