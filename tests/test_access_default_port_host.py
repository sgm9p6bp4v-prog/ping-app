"""Regression tests for AccessBoundary default-port Host matching."""

from __future__ import annotations

import pytest

from netping.access import AccessBoundary


def _proxied_scope(host: str, *, scheme: str = "http") -> dict:
    return {
        "type": "http",
        "scheme": scheme,
        "method": "GET",
        "path": "/api/info",
        "client": ("10.0.0.10", 54321),
        "headers": [
            (b"host", host.encode("ascii")),
            (b"x-ping-proxy-token", b"fixture-token"),
        ],
    }


@pytest.mark.parametrize(
    ("configured_origin", "request_host"),
    [
        ("https://ping.example.com:443", "ping.example.com"),
        ("https://ping.example.com", "ping.example.com:443"),
        ("http://ping.example.com:80", "ping.example.com"),
        ("http://ping.example.com", "ping.example.com:80"),
        ("https://[2001:db8::1]:443", "[2001:db8::1]"),
        ("https://[2001:db8::1]", "[2001:db8::1]:443"),
    ],
    ids=[
        "https-explicit-443-allows-bare-host",
        "https-bare-origin-allows-explicit-443",
        "http-explicit-80-allows-bare-host",
        "http-bare-origin-allows-explicit-80",
        "ipv6-https-explicit-443-allows-bare-host",
        "ipv6-https-bare-origin-allows-explicit-443",
    ],
)
def test_access_boundary_normalizes_default_ports_for_public_hosts(
    configured_origin: str,
    request_host: str,
) -> None:
    policy = AccessBoundary(None, proxy_token="fixture-token", origins=[configured_origin])
    assert policy._allowed(_proxied_scope(request_host)) is True


@pytest.mark.parametrize(
    ("configured_origin", "request_host", "expected"),
    [
        ("https://ping.example.com", "ping.example.com", True),
        ("https://ping.example.com:8443", "ping.example.com:8443", True),
        ("https://ping.example.com:8443", "ping.example.com", False),
        ("https://ping.example.com:80", "ping.example.com", False),
        ("http://ping.example.com:443", "ping.example.com", False),
        ("https://ping.example.com", "ping.example.com:80", False),
        ("https://ping.example.com", "evil.example.com", False),
    ],
    ids=[
        "https-happy-path-bare-host",
        "https-custom-port-exact-match",
        "https-custom-port-rejects-bare-host",
        "https-port-80-is-not-https-default",
        "http-port-443-is-not-http-default",
        "https-origin-rejects-explicit-port-80",
        "unknown-host-rejected",
    ],
)
def test_access_boundary_preserves_custom_and_mismatched_port_rules(
    configured_origin: str,
    request_host: str,
    expected: bool,
) -> None:
    policy = AccessBoundary(None, proxy_token="fixture-token", origins=[configured_origin])
    assert policy._allowed(_proxied_scope(request_host)) is expected
