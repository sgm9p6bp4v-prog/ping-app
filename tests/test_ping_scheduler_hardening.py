"""Hardening tests for PingScheduler constructor and interface-binding validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from netping.pinger import PingScheduler
from netping.store import Store


def _make_store(tmp_path: Path) -> Store:
    return Store(tmp_path / "ping.db", flush_interval_s=0.05)


@pytest.mark.parametrize("bad_max", [0, True, False, 1.5, "64"])
def test_ping_scheduler_rejects_invalid_max_concurrent(
    tmp_path: Path, bad_max: Any
) -> None:
    store = _make_store(tmp_path)
    with pytest.raises(ValueError, match="max_concurrent"):
        PingScheduler(store, max_concurrent=bad_max)


@pytest.mark.parametrize(
    "bad_timeout",
    [0, 0.0, -1.0, 300.1, float("nan"), float("inf"), float("-inf"), True, False, "2.0"],
)
def test_ping_scheduler_rejects_invalid_timeout_s(
    tmp_path: Path, bad_timeout: Any
) -> None:
    store = _make_store(tmp_path)
    with pytest.raises(ValueError, match="timeout_s"):
        PingScheduler(store, timeout_s=bad_timeout)


@pytest.mark.parametrize(
    "bad_interface",
    ["-i", "en0\n", "en0 en1", "../eth0", "eth0\\bad", "en0\x00", 123],
)
def test_set_ping_interface_rejects_invalid_interface_without_mutating_state(
    tmp_path: Path, bad_interface: Any
) -> None:
    sched = PingScheduler(_make_store(tmp_path))
    sched.set_ping_interface("en0", source_address="192.0.2.10")
    gen_before = sched._binding_generation

    with pytest.raises(ValueError, match="interface"):
        sched.set_ping_interface(bad_interface)

    assert sched.ping_interface == "en0"
    assert sched.ping_source_address == "192.0.2.10"
    assert sched._binding_generation == gen_before


@pytest.mark.parametrize(
    "bad_source",
    ["not-an-ip", "fe80::1%en0", "192.0.2.1\n", "192.0.2.1 ", 123],
)
def test_set_ping_interface_rejects_invalid_source_address_without_mutating_state(
    tmp_path: Path, bad_source: Any
) -> None:
    sched = PingScheduler(_make_store(tmp_path))
    sched.set_ping_interface("en0", source_address="192.0.2.10")
    gen_before = sched._binding_generation

    with pytest.raises(ValueError, match="source_address"):
        sched.set_ping_interface("eth0", source_address=bad_source)

    assert sched.ping_interface == "en0"
    assert sched.ping_source_address == "192.0.2.10"
    assert sched._binding_generation == gen_before
