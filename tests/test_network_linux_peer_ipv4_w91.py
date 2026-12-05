"""Regression test for Linux point-to-point (peer) IPv4 addresses in _linux_address_map."""

from __future__ import annotations

from netping import network


def test_linux_address_map_parses_point_to_point_peer_and_cidr(monkeypatch) -> None:
    sample = (
        "2: eth0    inet 192.168.1.10/24 brd 192.168.1.255 scope global eth0\\       valid_lft forever\n"
        "4: tun0    inet 10.8.0.2 peer 10.8.0.1/32 scope global tun0\\       valid_lft forever\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    mapped = network._linux_address_map()

    assert mapped == {
        "eth0": ["192.168.1.10"],
        "tun0": ["10.8.0.2"],
    }
