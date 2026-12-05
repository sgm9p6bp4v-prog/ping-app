"""Regression tests for strict ASCII RTT digit matching in netping.parser.parse_ping_output."""

from __future__ import annotations

import pytest

from netping.parser import parse_ping_output


@pytest.mark.parametrize(
    ("output", "os_name"),
    [
        ("64 bytes from 8.8.8.8: icmp_seq=1 ttl=56 time=\u0661\u0662 ms\n", "Linux"),
        ("64 bytes from 8.8.8.8: icmp_seq=1 ttl=56 time=\uff11\uff12.\uff15 ms\n", "Darwin"),
        ("Reply from 8.8.8.8: bytes=32 time=\u0661\u0664ms TTL=118\n", "Windows"),
        ("Risposta da 8.8.8.8: byte=32 tempo=\uff11\uff14ms TTL=118\n", "Windows"),
    ],
    ids=[
        "linux-arabic-indic-digits",
        "macos-fullwidth-digits",
        "windows-arabic-indic-digits",
        "windows-it-fullwidth-digits",
    ],
)
def test_parse_ping_output_ignores_non_ascii_unicode_digits(
    output: str, os_name: str
) -> None:
    result = parse_ping_output(output, os_name)

    assert result == {"rtt_ms": None, "success": False, "error": "No response"}


def test_parse_ping_output_happy_path_parses_ascii_unix_and_windows_rtt() -> None:
    unix_result = parse_ping_output(
        "64 bytes from 8.8.8.8: icmp_seq=1 ttl=56 time=12.3 ms\n", "Linux"
    )
    assert unix_result == {"rtt_ms": 12.3, "success": True, "error": None}

    win_result = parse_ping_output(
        "Risposta da 8.8.8.8: byte=32 tempo=14ms TTL=118\n", "Windows"
    )
    assert win_result == {"rtt_ms": 14.0, "success": True, "error": None}
