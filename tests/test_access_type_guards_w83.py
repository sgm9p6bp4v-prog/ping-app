"""Regression tests for non-string input safety in netping.access helpers."""

from __future__ import annotations

from typing import Any

import pytest

from netping.access import is_loopback, parse_origin


@pytest.mark.parametrize("bad_host", [None, 123, b"127.0.0.1", ["localhost"]])
def test_is_loopback_returns_false_for_non_string_inputs(bad_host: Any) -> None:
    assert is_loopback(bad_host) is False


@pytest.mark.parametrize("bad_origin", [None, 123, b"http://localhost", ["http://localhost"]])
def test_parse_origin_returns_none_for_non_string_inputs(bad_origin: Any) -> None:
    assert parse_origin(bad_origin) is None


def test_access_helpers_happy_path_accept_valid_loopback_and_origin() -> None:
    assert is_loopback("localhost") is True
    assert is_loopback("127.0.0.1") is True
    assert parse_origin("https://proxy.invalid:8443") == ("https", "proxy.invalid", 8443)
