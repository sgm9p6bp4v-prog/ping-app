"""Regression tests for IPv6 scope_id validation in netping.api._validate_address."""

from __future__ import annotations

import pytest

from netping.api import HostIn, HostPatch, _validate_address


@pytest.mark.parametrize(
    "bad_address",
    [
        "fe80::1%;id",
        "fe80::1%$(whoami)",
        "fe80::1%eth0:1",
        "fe80::1%-f",
        "fe80::1%eth 0",
        "fe80::1%eth\x00",
    ],
    ids=["semicolon", "subshell", "colon", "leading-dash", "whitespace", "control-char"],
)
def test_validate_address_rejects_unsafe_ipv6_scope_ids(bad_address: str) -> None:
    with pytest.raises(ValueError, match="IPv6 scope"):
        _validate_address(bad_address)


def test_host_models_reject_unsafe_ipv6_scope_id() -> None:
    with pytest.raises(ValueError, match="IPv6 scope"):
        HostIn(name="link-local", address="fe80::1%-f")
    with pytest.raises(ValueError, match="IPv6 scope"):
        HostPatch(address="fe80::1%;id")


@pytest.mark.parametrize(
    "valid_address",
    [
        "fe80::1%eth0",
        "fe80::1%eth0.100",
        "2001:db8::1",
        "8.8.8.8",
        "router.local",
    ],
)
def test_validate_address_accepts_valid_addresses(valid_address: str) -> None:
    assert _validate_address(valid_address) == valid_address
    host = HostIn(name="valid", address=valid_address)
    assert host.address == valid_address
