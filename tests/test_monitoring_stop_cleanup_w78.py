"""Regression tests for MonitoringController.stop cleanup on scheduler failure."""

from __future__ import annotations

import pytest

from netping.monitoring import MonitoringController
from netping.store import Host
from netping.ws import WebSocketHub


class _FakeStore:
    async def disabled_group_names(self) -> set[str]:
        return set()

    async def list_hosts(self) -> list[Host]:
        return [
            Host(
                id=1,
                name="Router",
                address="192.168.1.1",
                group_name="Default",
                interval_s=1.0,
                enabled=True,
                created_at="2026-01-01T00:00:00Z",
            )
        ]


class _FakeScheduler:
    def __init__(self, *, fail_stop: bool = False) -> None:
        self.store = _FakeStore()
        self.sample_observer = None
        self.sample_allowed = None
        self.fail_stop = fail_stop
        self.start_calls = 0
        self.stop_calls = 0

    async def start(self) -> None:
        self.start_calls += 1

    async def stop(self) -> None:
        self.stop_calls += 1
        if self.fail_stop:
            raise RuntimeError("scheduler teardown failed")


async def test_monitoring_stop_happy_path_resets_state_and_broadcasts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduler = _FakeScheduler(fail_stop=False)
    hub = WebSocketHub()
    broadcasts: list[dict] = []

    async def _capture_broadcast(message: dict) -> None:
        broadcasts.append(message)

    monkeypatch.setattr(hub, "broadcast", _capture_broadcast)
    ctrl = MonitoringController(scheduler, hub, duration_s=60)  # type: ignore[arg-type]

    await ctrl.start(packet_limit=5)
    stopped = await ctrl.stop()

    assert stopped["active"] is False
    assert stopped["expires_at"] is None
    assert stopped["limit_mode"] == "duration"
    assert stopped["packet_limit"] is None
    assert stopped["packet_counts"] == {}
    assert broadcasts[-1]["type"] == "monitoring_state"
    assert broadcasts[-1]["active"] is False


@pytest.mark.parametrize("use_packet_limit", [False, True], ids=["duration-mode", "packet-mode"])
async def test_monitoring_stop_resets_state_and_broadcasts_when_scheduler_stop_fails(
    monkeypatch: pytest.MonkeyPatch, use_packet_limit: bool
) -> None:
    scheduler = _FakeScheduler(fail_stop=True)
    hub = WebSocketHub()
    broadcasts: list[dict] = []

    async def _capture_broadcast(message: dict) -> None:
        broadcasts.append(message)

    monkeypatch.setattr(hub, "broadcast", _capture_broadcast)
    ctrl = MonitoringController(scheduler, hub, duration_s=60)  # type: ignore[arg-type]

    if use_packet_limit:
        await ctrl.start(packet_limit=5)
    else:
        await ctrl.start()

    with pytest.raises(RuntimeError, match="scheduler teardown failed"):
        await ctrl.stop()

    status = ctrl.status()
    assert status["active"] is False
    assert status["expires_at"] is None
    assert status["limit_mode"] == "duration"
    assert status["packet_limit"] is None
    assert status["packet_counts"] == {}
    assert broadcasts[-1]["type"] == "monitoring_state"
    assert broadcasts[-1]["active"] is False

    # Verify controller is not wedged active and can restart cleanly.
    restarted = await ctrl.start()
    assert restarted["active"] is True
    assert scheduler.start_calls == 2
    scheduler.fail_stop = False
    await ctrl.shutdown()
