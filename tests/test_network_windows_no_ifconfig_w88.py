from __future__ import annotations

import pytest

from netping import network


def test_interface_address_map_windows_empty_does_not_call_ifconfig(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(network.platform, "system", lambda: "Windows")
    monkeypatch.setattr(network, "_windows_address_map", lambda: {})

    def _forbid_ifconfig() -> dict[str, list[str]]:
        raise AssertionError("ifconfig must not be called on Windows")

    monkeypatch.setattr(network, "_ifconfig_address_map", _forbid_ifconfig)

    assert network._interface_address_map() == {}


def test_interface_address_map_windows_returns_windows_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(network.platform, "system", lambda: "Windows")
    expected = {"Ethernet": ["192.168.1.10"]}
    monkeypatch.setattr(network, "_windows_address_map", lambda: expected)

    def _forbid_ifconfig() -> dict[str, list[str]]:
        raise AssertionError("ifconfig must not be called on Windows")

    monkeypatch.setattr(network, "_ifconfig_address_map", _forbid_ifconfig)

    assert network._interface_address_map() == expected
