"""Regression tests for strict TCP port validation in netping.check_ready.readiness_port."""

from __future__ import annotations

from typing import Any

import pytest

from netping import check_ready


@pytest.mark.parametrize(
    "bad_port",
    [
        True,
        False,
        8000,
        8000.9,
        None,
        "",
        "   ",
        "80_00",
        "+8000",
        "-1",
        " 8000 ",
        "8000\n",
        "\u0668\u0660\u0660\u0660",
        "abc",
    ],
    ids=[
        "bool-true",
        "bool-false",
        "int-type",
        "float-truncation",
        "none",
        "empty",
        "whitespace",
        "underscore-separator",
        "plus-sign",
        "negative",
        "surrounding-spaces",
        "trailing-newline",
        "unicode-digits",
        "alphabetic",
    ],
)
def test_readiness_port_rejects_non_string_and_non_strict_ascii_digits(bad_port: Any) -> None:
    with pytest.raises(ValueError, match="PING_PORT must be an integer between 1 and 65535"):
        check_ready.readiness_port(bad_port)


@pytest.mark.parametrize("out_of_range", ["0", "65536", "99999"])
def test_readiness_port_rejects_out_of_range_tcp_ports(out_of_range: str) -> None:
    with pytest.raises(ValueError, match="PING_PORT must be an integer between 1 and 65535"):
        check_ready.readiness_port(out_of_range)


def test_main_check_bind_rejects_underscore_ping_port(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "80_00")

    rc = check_ready.main(check_bind=True)

    assert rc == 1
    assert "PING_PORT" in capsys.readouterr().err


def test_readiness_port_and_main_check_bind_accept_valid_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert check_ready.readiness_port("1") == 1
    assert check_ready.readiness_port("8000") == 8000
    assert check_ready.readiness_port("65535") == 65535

    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")
    assert check_ready.main(check_bind=True) == 0
