"""W87: _windows_address_map() must validate IPv4 addresses like Unix/Darwin maps."""

from __future__ import annotations

from unittest.mock import patch

from netping import network


def test_windows_address_map_filters_invalid_ipv4_entries() -> None:
    fake_config = [
        {
            "InterfaceAlias": "Ethernet",
            "IPv4Address": ["fe80::1", "192.168.1.10", "999.0.0.1"],
        },
        {
            "InterfaceAlias": "BrokenAdapter",
            "IPv4Address": ["not-an-ip"],
        },
    ]

    with patch.object(network, "_windows_ip_configuration", return_value=fake_config):
        result = network._windows_address_map()

    assert result == {"Ethernet": ["192.168.1.10"]}


def test_windows_address_map_preserves_valid_ipv4_addresses() -> None:
    fake_config = [
        {
            "InterfaceAlias": "Wi-Fi",
            "IPv4Address": ["10.0.0.5", "10.0.0.6"],
        }
    ]

    with patch.object(network, "_windows_ip_configuration", return_value=fake_config):
        result = network._windows_address_map()

    assert result == {"Wi-Fi": ["10.0.0.5", "10.0.0.6"]}
