"""Regression test for non-string InterfaceAlias in detect_default_interface on Windows."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from netping import network


class TestWindowsDefaultInterfaceAliasType(unittest.TestCase):
    def test_detect_default_interface_ignores_non_string_interface_alias(self) -> None:
        config = [
            {"InterfaceAlias": 123, "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": True, "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": ["Ethernet"], "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": {"name": "Wi-Fi"}, "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": None, "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": "   ", "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": "  Ethernet  ", "DefaultGateway": "192.168.1.1"},
        ]

        with (
            patch.object(network.platform, "system", return_value="Windows"),
            patch.object(network, "_windows_ip_configuration", return_value=config),
        ):
            default_iface = network.detect_default_interface()

        self.assertEqual(default_iface, "Ethernet")

    def test_detect_default_interface_windows_empty_and_valid_paths(self) -> None:
        with (
            patch.object(network.platform, "system", return_value="Windows"),
            patch.object(network, "_windows_ip_configuration", return_value=[]),
        ):
            self.assertIsNone(network.detect_default_interface())

        only_invalid = [
            {"InterfaceAlias": 42, "DefaultGateway": "10.0.0.1"},
            {"InterfaceAlias": "Wi-Fi", "DefaultGateway": []},
        ]
        with (
            patch.object(network.platform, "system", return_value="Windows"),
            patch.object(network, "_windows_ip_configuration", return_value=only_invalid),
        ):
            self.assertIsNone(network.detect_default_interface())

        valid = [
            {"InterfaceAlias": "Wi-Fi", "DefaultGateway": ["192.168.1.1"]},
            {"InterfaceAlias": "Ethernet", "DefaultGateway": "10.0.0.1"},
        ]
        with (
            patch.object(network.platform, "system", return_value="Windows"),
            patch.object(network, "_windows_ip_configuration", return_value=valid),
        ):
            self.assertEqual(network.detect_default_interface(), "Wi-Fi")
