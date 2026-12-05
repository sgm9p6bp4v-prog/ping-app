"""Hardening tests for netping.network interface selection and IPv4 address parsing."""

from __future__ import annotations

import pytest

from netping import network


@pytest.mark.parametrize("bad_name", [123, True, "-c1", "--help", "eth0\n", "eth0\x00", "eth0\x7f"])
def test_normalize_interface_selection_rejects_non_string_option_and_control_chars(bad_name) -> None:
    assert network.normalize_interface_selection(bad_name) == network.AUTO_INTERFACE


def test_linux_address_map_ignores_invalid_ipv4_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = (
        "2: eth0    inet 999.999.999.999/24 scope global eth0\n"
        "2: eth0    inet 192.168.1.10/24 scope global eth0\n"
        "3: bad0    inet .../24 scope global bad0\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._linux_address_map() == {"eth0": ["192.168.1.10"]}


def test_ifconfig_address_map_ignores_invalid_ipv4_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = (
        "en0: flags=8863<UP,BROADCAST,RUNNING>\n"
        "\tinet 999.1.2.3 netmask 0xffffff00\n"
        "\tinet 10.0.0.5 netmask 0xffffff00\n"
    )
    monkeypatch.setattr(network, "_run", lambda _cmd: sample)

    assert network._ifconfig_address_map() == {"en0": ["10.0.0.5"]}


def test_darwin_address_map_skips_option_like_names_and_invalid_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:2] == ["ipconfig", "getifaddr"]:
            return "not-an-ip\n"
        return ""

    monkeypatch.setattr(network.socket, "if_nameindex", lambda: [(1, "-bad"), (2, "en0")])
    monkeypatch.setattr(network, "_run", fake_run)

    mapped = network._darwin_address_map()

    assert mapped == {}
    assert not any("-bad" in cmd for cmd in calls)


@pytest.mark.parametrize(
    "addresses,expected",
    [
        (["0.0.0.0", "999.1.1.1", "10.0.0.5"], "10.0.0.5"),
        (["0.0.0.0", "not-an-ip"], None),
    ],
)
def test_binding_address_skips_unspecified_and_invalid_entries(
    addresses: list[str], expected: str | None
) -> None:
    assert network._binding_address(addresses) == expected
