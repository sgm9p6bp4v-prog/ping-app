"""Regression tests for Settings.monitoring_duration_s upper bound matching MonitoringController."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from netping.config import get_settings, reset_settings
from netping.monitoring import _MAX_DURATION_S


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    reset_settings()
    yield
    reset_settings()


def test_settings_accepts_max_monitoring_duration_happy_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PING_MONITORING_DURATION_S", str(_MAX_DURATION_S))
    settings = get_settings()
    assert settings.monitoring_duration_s == _MAX_DURATION_S


@pytest.mark.parametrize("bad_duration", [str(_MAX_DURATION_S + 1), "999999999"])
def test_settings_rejects_monitoring_duration_above_one_year(
    monkeypatch: pytest.MonkeyPatch, bad_duration: str
) -> None:
    monkeypatch.setenv("PING_MONITORING_DURATION_S", bad_duration)
    with pytest.raises(ValidationError):
        get_settings()
