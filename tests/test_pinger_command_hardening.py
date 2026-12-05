"""Regression tests for pinger subprocess argument injection and bounds hardening."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from netping import pinger
from netping.pinger import build_ping_command, do_ping


@pytest.mark.parametrize(
    "bad_host",
    [
        "-f",
        "--flood",
        "8.8.8.8 -f",
        "8.8.8.8\x00evil",
        "8.8.8.8\r\n",
        "   ",
        "",
    ],
    ids=[
        "short-flag",
        "long-flag",
        "embedded-space",
        "nul-byte",
        "crlf",
        "whitespace-only",
        "empty",
    ],
)
def test_build_ping_command_rejects_injected_or_invalid_host(bad_host: str) -> None:
    with pytest.raises(ValueError, match="host"):
        build_ping_command(bad_host)


@pytest.mark.parametrize(
    "bad_interface",
    [
        "-f",
        "eth0 -f",
        "eth0\x00",
        "../eth0",
        "   ",
    ],
    ids=[
        "leading-dash",
        "embedded-space",
        "nul-byte",
        "path-traversal",
        "whitespace-only",
    ],
)
def test_build_ping_command_rejects_injected_or_invalid_interface(
    monkeypatch: pytest.MonkeyPatch, bad_interface: str
) -> None:
    monkeypatch.setattr(pinger.platform, "system", lambda: "Linux")
    with pytest.raises(ValueError, match="interface"):
        build_ping_command("8.8.8.8", interface=bad_interface)


@pytest.mark.parametrize(
    ("os_name", "bad_source"),
    [
        ("Darwin", "-f"),
        ("Darwin", "not-an-ip"),
        ("Windows", "-f:evil"),
        ("Darwin", "192.168.1.1\r\n"),
    ],
    ids=[
        "darwin-flag",
        "darwin-non-ip",
        "windows-colon-flag",
        "darwin-crlf",
    ],
)
def test_build_ping_command_rejects_invalid_source_address(
    monkeypatch: pytest.MonkeyPatch, os_name: str, bad_source: str
) -> None:
    monkeypatch.setattr(pinger.platform, "system", lambda: os_name)
    with pytest.raises(ValueError, match="source_address"):
        build_ping_command("2001:db8::1", source_address=bad_source)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"count": 0},
        {"count": -1},
        {"count": True},
        {"timeout_s": 0.0},
        {"timeout_s": -2.0},
        {"timeout_s": float("inf")},
        {"timeout_s": True},
    ],
    ids=[
        "count-zero",
        "count-negative",
        "count-bool",
        "timeout-zero",
        "timeout-negative",
        "timeout-inf",
        "timeout-bool",
    ],
)
def test_build_ping_command_rejects_invalid_count_and_timeout(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        build_ping_command("8.8.8.8", **kwargs)


async def test_do_ping_blocks_injected_host_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spawn = AsyncMock(side_effect=AssertionError("unexpected subprocess"))
    monkeypatch.setattr(pinger.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ValueError, match="host"):
        await do_ping("-f")
    spawn.assert_not_called()
