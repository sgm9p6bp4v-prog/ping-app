"""Regression tests for netping.config Settings runtime bounds and non-finite guards."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from netping.config import get_settings, reset_settings


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    reset_settings()
    yield
    reset_settings()


@pytest.mark.parametrize(
    ("env_var", "bad_value"),
    [
        ("PING_PORT", "0"),
        ("PING_PORT", "-1"),
        ("PING_PORT", "65536"),
        ("PING_SAMPLE_RETENTION_DAYS", "0"),
        ("PING_SAMPLE_RETENTION_DAYS", "-7"),
        ("PING_EVENT_RETENTION_DAYS", "0"),
        ("PING_EVENT_RETENTION_DAYS", "-1"),
        ("PING_MAX_CONCURRENT_PINGS", "0"),
        ("PING_MAX_CONCURRENT_PINGS", "-5"),
        ("PING_MAX_CONCURRENT_PINGS", "5000"),
        ("PING_DEFAULT_INTERVAL_S", "0.1"),
        ("PING_DEFAULT_INTERVAL_S", "61.0"),
        ("PING_DEFAULT_INTERVAL_S", "nan"),
        ("PING_PING_TIMEOUT_S", "0.0"),
        ("PING_PING_TIMEOUT_S", "301.0"),
        ("PING_PING_TIMEOUT_S", "inf"),
        ("PING_SLOW_THRESHOLD_MS", "0.0"),
        ("PING_SLOW_THRESHOLD_MS", "nan"),
        ("PING_WRITE_FLUSH_INTERVAL_S", "0.0"),
        ("PING_WRITE_FLUSH_INTERVAL_S", "61.0"),
        ("PING_WRITE_FLUSH_INTERVAL_S", "inf"),
        ("PING_MONITORING_DURATION_S", "0"),
        ("PING_MONITORING_DURATION_S", "-10"),
    ],
    ids=[
        "port-zero",
        "port-negative",
        "port-above-65535",
        "sample-retention-zero",
        "sample-retention-negative",
        "event-retention-zero",
        "event-retention-negative",
        "max-concurrent-zero",
        "max-concurrent-negative",
        "max-concurrent-above-1024",
        "default-interval-too-low",
        "default-interval-too-high",
        "default-interval-nan",
        "ping-timeout-zero",
        "ping-timeout-too-high",
        "ping-timeout-inf",
        "slow-threshold-zero",
        "slow-threshold-nan",
        "write-flush-interval-zero",
        "write-flush-interval-too-high",
        "write-flush-interval-inf",
        "monitoring-duration-zero",
        "monitoring-duration-negative",
    ],
)
def test_settings_rejects_out_of_bounds_or_non_finite_runtime_values(
    monkeypatch: pytest.MonkeyPatch, env_var: str, bad_value: str
) -> None:
    monkeypatch.setenv(env_var, bad_value)
    with pytest.raises(ValidationError):
        get_settings()
