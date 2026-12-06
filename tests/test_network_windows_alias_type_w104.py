"""Regression test for non-string InterfaceAlias in _windows_address_map."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from netping import network


class TestWindowsAddressMapAliasType(unittest.TestCase):
    def test_windows_address_map_ignores_non_string_interface_alias(self) -> None:
        config = [
            {"InterfaceAlias": 123, "IPv4Address": "10.0.0.1"},
            {"InterfaceAlias": True, "IPv4Address": "10.0.0.2"},
            {"InterfaceAlias": ["Ethernet"], "IPv4Address": "10.0.0.3"},
            {"InterfaceAlias": {"name": "Wi-Fi"}, "IPv4Address": "10.0.0.4"},
            {"InterfaceAlias": None, "IPv4Address": "10.0.0.5"},
            {"InterfaceAlias": "   ", "IPv4Address": "10.0.0.6"},
            {"InterfaceAlias": "  Ethernet  ", "IPv4Address": "192.168.1.10"},
        ]

        with patch.object(network, "_windows_ip_configuration", return_value=config):
            mapped = network._windows_address_map()

        self.assertEqual(mapped, {"Ethernet": ["192.168.1.10"]})

    def test_windows_address_map_valid_and_empty_configs(self) -> None:
        with patch.object(network, "_windows_ip_configuration", return_value=[]):
            self.assertEqual(network._windows_address_map(), {})

        valid = [
            {"InterfaceAlias": "Wi-Fi", "IPv4Address": ["192.168.1.20", "192.168.1.20"]},
            {"InterfaceAlias": "Ethernet", "IPv4Address": "10.1.2.3"},
        ]
        with patch.object(network, "_windows_ip_configuration", return_value=valid):
            self.assertEqual(
                network._windows_address_map(),
                {"Wi-Fi": ["192.168.1.20"], "Ethernet": ["10.1.2.3"]},
            )
