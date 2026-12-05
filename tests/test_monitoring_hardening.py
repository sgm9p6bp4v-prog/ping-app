"""Hardening tests for netping.monitoring.MonitoringController."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from netping.monitoring import MonitoringController
from netping.store import Host


def _make_controller(*, start_side_effect=None) -> tuple[MonitoringController, SimpleNamespace]:
    store = SimpleNamespace(
        disabled_group_names=AsyncMock(return_value=set()),
        list_hosts=AsyncMock(
            return_value=[
                Host(
                    id=1,
                    name="router",
                    address="192.168.1.1",
                    group_name="lan",
                    interval_s=1.0,
                    enabled=True,
                    created_at="2026-01-01T00:00:00Z",
                )
            ]
        ),
    )
    scheduler = SimpleNamespace(
        store=store,
        start=AsyncMock(side_effect=start_side_effect),
        stop=AsyncMock(),
        sample_observer=None,
        sample_allowed=None,
    )
    hub = SimpleNamespace(broadcast=AsyncMock())
    return MonitoringController(scheduler, hub, duration_s=60), scheduler


@pytest.mark.parametrize(
    "bad_duration",
    [0, 0.0, -5, float("nan"), float("inf"), float("-inf"), True, False, "30", None],
)
def test_init_rejects_invalid_duration_s(bad_duration) -> None:
    scheduler = SimpleNamespace(sample_observer=None, sample_allowed=None)
    hub = SimpleNamespace(broadcast=AsyncMock())
    with pytest.raises(ValueError, match="duration_s"):
        MonitoringController(scheduler, hub, duration_s=bad_duration)


async def test_start_rejects_bool_packet_limit() -> None:
    controller, scheduler = _make_controller()
    with pytest.raises(ValueError, match="packet_limit"):
        await controller.start(packet_limit=True)
    scheduler.start.assert_not_awaited()
    assert controller.status()["active"] is False
    assert controller.status()["packet_limit"] is None


@pytest.mark.parametrize("packet_limit", [5, None])
async def test_start_rolls_back_packet_state_when_scheduler_start_fails(packet_limit) -> None:
    controller, _ = _make_controller(start_side_effect=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        await controller.start(packet_limit=packet_limit)

    status = controller.status()
    assert status["active"] is False
    assert status["limit_mode"] == "duration"
    assert status["packet_limit"] is None
    assert status["packet_counts"] == {}
