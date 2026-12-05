"""Hardening tests for netping.parser.parse_ping_output."""

from __future__ import annotations

import pytest

from netping.parser import parse_ping_output


@pytest.mark.parametrize("bad_output", [None, 123, b"64 bytes from 1.1.1.1: time=12.3 ms\n"])
def test_parse_ping_output_rejects_non_string_output(bad_output) -> None:
    result = parse_ping_output(bad_output, "Linux")
    assert result == {"rtt_ms": None, "success": False, "error": "No response"}


@pytest.mark.parametrize(
    "output,expected_error",
    [
        ("64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time=. ms\n", "No response"),
        ("64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time=.. ms\n", "No response"),
        ("64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time=1.2.3 ms\n", "No response"),
        (
            "64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time=1..2 ms\n"
            "Destination Host Unreachable\n",
            "Host unreachable",
        ),
    ],
)
def test_parse_ping_output_unix_malformed_rtt_does_not_crash(
    output: str, expected_error: str
) -> None:
    result = parse_ping_output(output, "Linux")
    assert result == {"rtt_ms": None, "success": False, "error": expected_error}


@pytest.mark.parametrize(
    "output,os_name,expected_error",
    [
        (f"64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time={'9' * 400} ms\n", "Linux", "No response"),
        (
            f"64 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time={'9' * 400} ms\nRequest timeout\n",
            "Darwin",
            "Request timed out",
        ),
        (
            f"Reply from 8.8.8.8: bytes=32 time={'9' * 400}ms TTL=118\n",
            "Windows",
            "No response",
        ),
        (
            f"Risposta da 8.8.8.8: byte=32 tempo={'9' * 400}ms TTL=118\nTempo scaduto.\n",
            "Windows",
            "Request timed out",
        ),
    ],
)
def test_parse_ping_output_rejects_non_finite_rtt_overflow(
    output: str, os_name: str, expected_error: str
) -> None:
    result = parse_ping_output(output, os_name)
    assert result == {"rtt_ms": None, "success": False, "error": expected_error}
