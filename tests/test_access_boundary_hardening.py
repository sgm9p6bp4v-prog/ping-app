"""Regression tests for AccessBoundary origin, loopback, and healthz hardening."""

from __future__ import annotations

import pytest

from netping.access import AccessBoundary, is_loopback, parse_origin


@pytest.mark.parametrize(
    "raw_origin",
    [
        "http://127.0.0.1:0",
        "https://proxy.invalid:0",
        "http://localhost\x00",
        "http://proxy.invalid\x01",
        "http://proxy.invalid\x7f",
        "http://[::1%eth0]:8000",
    ],
    ids=[
        "ipv4-port-zero",
        "https-port-zero",
        "nul-byte-host",
        "soh-control-host",
        "del-control-host",
        "ipv6-scope-id",
    ],
)
def test_parse_origin_rejects_port_zero_control_chars_and_ipv6_scope_id(raw_origin: str) -> None:
    assert parse_origin(raw_origin) is None


@pytest.mark.parametrize("host", ["::1%eth0", "::1%lo0"], ids=["eth0-scope", "lo0-scope"])
def test_is_loopback_rejects_ipv6_scope_id(host: str) -> None:
    assert is_loopback(host) is False


@pytest.mark.parametrize(
    "bad_origin",
    [
        "javascript://evil.invalid",
        "https://evil.invalid/path",
        "https://user:pass@evil.invalid",
        "https://evil.invalid:0",
    ],
    ids=["javascript-scheme", "origin-with-path", "origin-with-userinfo", "origin-port-zero"],
)
def test_access_boundary_rejects_invalid_configured_origins(bad_origin: str) -> None:
    with pytest.raises(ValueError, match="invalid origin"):
        AccessBoundary(None, proxy_token="fixture", origins=[bad_origin])


@pytest.mark.parametrize(
    "origin_headers",
    [
        [(b"origin", b"http://evil.example")],
        [(b"origin", b"http://127.0.0.1:8080")],
        [(b"origin", b"http://127.0.0.1"), (b"origin", b"http://evil.example")],
    ],
    ids=["cross-origin", "different-port", "duplicate-origin-headers"],
)
def test_healthz_rejects_cross_origin_or_duplicate_origin_headers(
    origin_headers: list[tuple[bytes, bytes]],
) -> None:
    policy = AccessBoundary(None, proxy_token=None, origins=[])
    scope = {
        "type": "http",
        "scheme": "http",
        "method": "GET",
        "path": "/healthz",
        "client": ("127.0.0.1", 12345),
        "headers": [(b"host", b"127.0.0.1"), *origin_headers],
    }
    assert policy._allowed(scope) is False
