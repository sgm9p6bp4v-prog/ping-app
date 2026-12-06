from __future__ import annotations

import unittest
from unittest.mock import patch

from netping import network


class LinuxColonInterfaceRegressionTests(unittest.TestCase):
    def test_linux_address_parser_accepts_colon_in_interface_name(self) -> None:
        output = "2: eth0:1    inet 192.0.2.10/24 scope global eth0:1\\\n"
        with (
            patch.object(network.platform, "system", return_value="Linux"),
            patch.object(network, "_run", return_value=output),
        ):
            self.assertEqual(network._linux_address_map(), {"eth0:1": ["192.0.2.10"]})

    def test_linux_address_parser_keeps_ordinary_interface_behavior(self) -> None:
        output = "2: eth0    inet 192.0.2.10/24 scope global eth0\\\n"
        with (
            patch.object(network.platform, "system", return_value="Linux"),
            patch.object(network, "_run", return_value=output),
        ):
            self.assertEqual(network._linux_address_map(), {"eth0": ["192.0.2.10"]})


if __name__ == "__main__":
    unittest.main()
