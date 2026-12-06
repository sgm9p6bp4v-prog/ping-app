from __future__ import annotations

import unittest

from netping.check_ready import readiness_port


class ReadinessPortDigitLimitTests(unittest.TestCase):
    def test_very_long_zero_padded_valid_port_is_accepted(self) -> None:
        self.assertEqual(readiness_port("0" * 5000 + "8000"), 8000)

    def test_very_long_out_of_range_port_uses_contract_error(self) -> None:
        with self.assertRaisesRegex(
            ValueError, "^PING_PORT must be an integer between 1 and 65535$"
        ):
            readiness_port("9" * 5000)

    def test_normal_valid_port_is_unchanged(self) -> None:
        self.assertEqual(readiness_port("8000"), 8000)


if __name__ == "__main__":
    unittest.main()
