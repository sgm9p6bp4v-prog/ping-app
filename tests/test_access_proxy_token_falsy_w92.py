"""Regression tests for falsy non-string proxy_token values in AccessBoundary."""

from __future__ import annotations

from typing import Any

import pytest

from netping.access import AccessBoundary


@pytest.mark.parametrize(
    "bad_token",
    [0, False, [], {}],
    ids=["zero", "false", "empty-list", "empty-dict"],
)
def test_access_boundary_rejects_falsy_non_string_proxy_token(bad_token: Any) -> None:
    with pytest.raises(ValueError, match="invalid proxy_token"):
        AccessBoundary(None, proxy_token=bad_token, origins=["https://ping.example.com"])


def test_access_boundary_unset_and_valid_proxy_token_still_work() -> None:
    for unset in (None, ""):
        policy = AccessBoundary(None, proxy_token=unset, origins=[])
        assert policy.proxy_token is None

    valid = AccessBoundary(
        None, proxy_token="valid-token-1234", origins=["https://ping.example.com"]
    )
    assert valid.proxy_token == b"valid-token-1234"
