"""Regression test for deduplicating IPv4 addresses in _linux_address_map."""

from __future__ import annotations

from netping import network


def test_linux_address_map_deduplicates_repeated_ipv4_per_interface(monkeypatch) -> None:
    sample = (
        "2: eth0    inet 192.168.1.10/24 brd 192.168.1.255 scope global eth0\\       valid_lft forever\n"
        "2: eth0@if3 inet 192.168.1.10/32 scope global eth0\\       valid_lft forever\n"
        "2: eth0    inet 192.168.1.20/24 scope global secondary eth0\\       valid_lft forever\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    mapped = network._linux_address_map()

    assert mapped == {"eth0": ["192.168.1.10", "192.168.1.20"]}


def test_linux_address_map_empty_and_invalid_lines(monkeypatch) -> None:
    monkeypatch.setattr(network, "_run", lambda _cmd: "")
    assert network._linux_address_map() == {}

    invalid = "2: eth0    inet 999.999.1.1/24 scope global eth0\nnot a valid line\n"
    monkeypatch.setattr(network, "_run", lambda _cmd: invalid)
    assert network._linux_address_map() == {}
