"""Regression tests for IP family matching in build_ping_command source binding."""

from __future__ import annotations

import pytest

from netping.pinger import build_ping_command


def test_build_ping_command_darwin_omits_mismatched_source_address_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("netping.pinger.platform.system", lambda: "Darwin")

    ipv6_target_ipv4_source = build_ping_command(
        "2001:4860:4860::8888",
        count=1,
        timeout_s=2.0,
        source_address="192.168.1.20",
    )
    ipv4_target_ipv6_source = build_ping_command(
        "8.8.8.8",
        count=1,
        timeout_s=2.0,
        source_address="2001:db8::1",
    )

    assert ipv6_target_ipv4_source == ["ping", "-c", "1", "-t", "2", "2001:4860:4860::8888"]
    assert ipv4_target_ipv6_source == ["ping", "-c", "1", "-t", "2", "8.8.8.8"]


def test_build_ping_command_windows_omits_ipv6_source_for_ipv4_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("netping.pinger.platform.system", lambda: "Windows")

    cmd = build_ping_command(
        "8.8.8.8",
        count=1,
        timeout_s=2.0,
        source_address="fe80::1",
    )

    assert cmd == ["ping", "-n", "1", "-w", "2000", "8.8.8.8"]


def test_build_ping_command_preserves_matching_family_and_hostname_source_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("netping.pinger.platform.system", lambda: "Darwin")
    assert build_ping_command("8.8.8.8", count=1, timeout_s=2.0, source_address="192.168.1.20") == [
        "ping", "-c", "1", "-t", "2", "-S", "192.168.1.20", "8.8.8.8",
    ]
    assert build_ping_command("2001:4860:4860::8888", count=1, timeout_s=2.0, source_address="2001:db8::1") == [
        "ping", "-c", "1", "-t", "2", "-S", "2001:db8::1", "2001:4860:4860::8888",
    ]
    assert build_ping_command("example.com", count=1, timeout_s=2.0, source_address="192.168.1.20") == [
        "ping", "-c", "1", "-t", "2", "-S", "192.168.1.20", "example.com",
    ]
    assert build_ping_command("8.8.8.8", count=1, timeout_s=2.0, source_address=None) == [
        "ping", "-c", "1", "-t", "2", "8.8.8.8",
    ]

    monkeypatch.setattr("netping.pinger.platform.system", lambda: "Windows")
    assert build_ping_command("2001:4860:4860::8888", count=1, timeout_s=2.0, source_address="fe80::1") == [
        "ping", "-n", "1", "-w", "2000", "-S", "fe80::1", "2001:4860:4860::8888",
    ]
