"""Regression tests for IPv6 scope_id validation in netping.pinger.build_ping_command."""

from __future__ import annotations

import pytest

from netping.pinger import build_ping_command


@pytest.mark.parametrize(
    "bad_host",
    [
        "fe80::1%;id",
        "fe80::1%$(whoami)",
        "fe80::1%/etc",
        "fe80::1%-f",
    ],
    ids=["semicolon", "subshell", "slash", "leading-dash-scope"],
)
def test_build_ping_command_rejects_unsafe_ipv6_scope_ids(bad_host: str) -> None:
    with pytest.raises(ValueError, match="invalid ping host"):
        build_ping_command(bad_host)


def test_build_ping_command_happy_path_accepts_valid_link_local_scope_and_ipv4() -> None:
    cmd_v6 = build_ping_command("fe80::1%eth0.100", count=1, timeout_s=2.0)
    assert cmd_v6[-1] == "fe80::1%eth0.100"

    cmd_v4 = build_ping_command("8.8.8.8", count=1, timeout_s=2.0)
    assert cmd_v4[-1] == "8.8.8.8"
