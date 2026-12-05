"""Regression tests for Windows address map merging and deduplication (W90)."""

from __future__ import annotations

from netping import network


def test_windows_address_map_merges_multiple_entries_for_same_interface(monkeypatch) -> None:
    monkeypatch.setattr(
        network,
        "_windows_ip_configuration",
        lambda: [
            {"InterfaceAlias": "Ethernet", "IPv4Address": "10.0.0.1"},
            {"InterfaceAlias": "Ethernet", "IPv4Address": ["10.0.0.2", "10.0.0.1"]},
            {"InterfaceAlias": "Wi-Fi", "IPv4Address": "192.168.1.5"},
        ],
    )

    mapped = network._windows_address_map()

    assert mapped == {
        "Ethernet": ["10.0.0.1", "10.0.0.2"],
        "Wi-Fi": ["192.168.1.5"],
    }


def test_windows_address_map_deduplicates_addresses_within_single_entry(monkeypatch) -> None:
    monkeypatch.setattr(
        network,
        "_windows_ip_configuration",
        lambda: [
            {"InterfaceAlias": "Ethernet", "IPv4Address": ["10.0.0.1", "10.0.0.1"]},
        ],
    )

    mapped = network._windows_address_map()

    assert mapped == {"Ethernet": ["10.0.0.1"]}
