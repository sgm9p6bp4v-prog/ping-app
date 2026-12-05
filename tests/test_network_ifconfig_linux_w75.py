"""Regression tests for Linux net-tools/BusyBox ifconfig parsing in netping.network."""

from __future__ import annotations

import pytest

from netping import network


def test_ifconfig_address_map_parses_bsd_colon_format_happy_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = (
        "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
        "\tinet6 fe80::1%en0 prefixlen 64 secured scopeid 0x4\n"
        "\tinet 10.0.0.5 netmask 0xffffff00 broadcast 10.0.0.255\n"
        "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
        "\tinet 127.0.0.1 netmask 0xff000000\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._ifconfig_address_map() == {
        "en0": ["10.0.0.5"],
        "lo0": ["127.0.0.1"],
    }


def test_ifconfig_address_map_parses_linux_nettools_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = (
        "eth0      Link encap:Ethernet  HWaddr 02:42:ac:11:00:02\n"
        "          inet addr:192.168.1.42  Bcast:192.168.1.255  Mask:255.255.255.0\n"
        "          inet6 addr: fe80::42:acff:fe11:2/64 Scope:Link\n"
        "\n"
        "eth0:0    Link encap:Ethernet  HWaddr 02:42:ac:11:00:02\n"
        "          inet addr:10.0.2.15  Bcast:10.0.2.255  Mask:255.255.255.0\n"
        "\n"
        "lo        Link encap:Local Loopback\n"
        "          inet addr:127.0.0.1  Mask:255.0.0.0\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._ifconfig_address_map() == {
        "eth0": ["192.168.1.42"],
        "eth0:0": ["10.0.2.15"],
        "lo": ["127.0.0.1"],
    }


def test_ifconfig_address_map_parses_colon_header_with_inet_addr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = (
        "eth0: flags=4163<UP,BROADCAST,RUNNING,MULTICAST>  mtu 1500\n"
        "        inet addr:172.16.0.10  Bcast:172.16.0.255  Mask:255.255.255.0\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._ifconfig_address_map() == {"eth0": ["172.16.0.10"]}


def test_ifconfig_address_map_parses_uncoloned_header_with_plain_inet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = (
        "wlan0     Link encap:Ethernet  HWaddr aa:bb:cc:dd:ee:ff\n"
        "          inet 192.168.10.20  netmask 255.255.255.0\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._ifconfig_address_map() == {"wlan0": ["192.168.10.20"]}
