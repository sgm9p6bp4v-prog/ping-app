from __future__ import annotations

import unittest
from unittest.mock import patch

from netping import network


class TestIfconfigHyphenInterface(unittest.TestCase):
    def test_ifconfig_fallback_keeps_address_for_plus_interface_name(self) -> None:
        output = (
            "tun+0: flags=4163<UP,BROADCAST,RUNNING>\n"
            "    inet 192.0.2.10 netmask 255.255.255.0\n"
        )
        with patch.object(network, "_run", return_value=output):
            self.assertEqual(network._ifconfig_address_map(), {"tun+0": ["192.0.2.10"]})

    def test_ifconfig_fallback_keeps_ordinary_interface_compatibility(self) -> None:
        output = (
            "en0: flags=8863<UP,BROADCAST,RUNNING>\n"
            "    inet 192.0.2.20 netmask 255.255.255.0\n"
        )
        with patch.object(network, "_run", return_value=output):
            self.assertEqual(network._ifconfig_address_map(), {"en0": ["192.0.2.20"]})


if __name__ == "__main__":
    unittest.main()
