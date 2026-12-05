"""Regression tests for AccessBoundary proxy_token validation."""

from __future__ import annotations

from typing import Any

import pytest

from netping.access import AccessBoundary


def _proxied_scope(token: bytes) -> dict[str, Any]:
    return {
        "type": "http",
        "scheme": "https",
        "method": "GET",
        "path": "/api/info",
        "client": ("10.0.0.10", 54321),
        "headers": [
            (b"host", b"ping.example.com"),
            (b"x-ping-proxy-token", token),
        ],
    }


def test_access_boundary_proxy_token_happy_path_and_loopback_mode() -> None:
    policy = AccessBoundary(
        None, proxy_token="fixture-token-123", origins=["https://ping.example.com"]
    )
    assert policy._allowed(_proxied_scope(b"fixture-token-123")) is True
    assert policy._allowed(_proxied_scope(b"wrong-token")) is False

    for unset_token in (None, ""):
        loopback_policy = AccessBoundary(None, proxy_token=unset_token, origins=[])
        assert loopback_policy.proxy_token is None
        assert loopback_policy._allowed(_proxied_scope(b"anything")) is False


@pytest.mark.parametrize(
    "bad_token",
    ["   ", "\t", "tok\r\n", "tok\x00", "tök\u00e9", 123],
    ids=["spaces", "tab", "crlf", "nul", "non-ascii", "int"],
)
def test_access_boundary_rejects_invalid_proxy_token(bad_token: Any) -> None:
    with pytest.raises(ValueError, match="proxy_token"):
        AccessBoundary(None, proxy_token=bad_token, origins=["https://ping.example.com"])
