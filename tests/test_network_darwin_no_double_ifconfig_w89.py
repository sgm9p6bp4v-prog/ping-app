from __future__ import annotations

from netping import network


def test_interface_address_map_darwin_empty_does_not_call_ifconfig_twice(monkeypatch) -> None:
    monkeypatch.setattr(network.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(network, "_darwin_address_map", lambda: {})

    def _fail_ifconfig() -> dict[str, list[str]]:
        raise AssertionError("ifconfig fallback must not be called again on Darwin")

    monkeypatch.setattr(network, "_ifconfig_address_map", _fail_ifconfig)

    assert network._interface_address_map() == {}


def test_interface_address_map_darwin_returns_darwin_map(monkeypatch) -> None:
    monkeypatch.setattr(network.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(network, "_darwin_address_map", lambda: {"en0": ["192.168.1.10"]})

    assert network._interface_address_map() == {"en0": ["192.168.1.10"]}
