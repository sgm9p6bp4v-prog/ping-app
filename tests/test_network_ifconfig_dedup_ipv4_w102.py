"""Regression test for deduplicating IPv4 addresses in _ifconfig_address_map."""

from __future__ import annotations

from netping import network


def test_ifconfig_address_map_deduplicates_repeated_ipv4_per_interface(monkeypatch) -> None:
    sample = (
        "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
        "\tinet 192.168.1.10 netmask 0xffffff00 broadcast 192.168.1.255\n"
        "\tinet 192.168.1.10 netmask 0xffffffff broadcast 192.168.1.10\n"
        "\tinet 192.168.1.20 netmask 0xffffff00 broadcast 192.168.1.255\n"
        "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
        "\tinet 127.0.0.1 netmask 0xff000000\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    mapped = network._ifconfig_address_map()

    assert mapped == {
        "en0": ["192.168.1.10", "192.168.1.20"],
        "lo0": ["127.0.0.1"],
    }


def test_ifconfig_address_map_empty_and_invalid_lines(monkeypatch) -> None:
    monkeypatch.setattr(network, "_run", lambda _cmd: "")
    assert network._ifconfig_address_map() == {}

    invalid = (
        "en0: flags=8863<UP> mtu 1500\n"
        "\tinet 999.999.1.1 netmask 0xffffff00\n"
        "\tinet 255.255.255.0 netmask 0xffffff00\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: invalid)
    assert network._ifconfig_address_map() == {}
