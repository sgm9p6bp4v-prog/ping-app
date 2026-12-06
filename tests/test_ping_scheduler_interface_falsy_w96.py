"""Regression tests for falsy non-string interface values in PingScheduler.set_ping_interface."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from netping.pinger import PingScheduler
from netping.store import Store


def _make_scheduler(tmp_path: Path) -> PingScheduler:
    return PingScheduler(Store(tmp_path / "ping.db", flush_interval_s=0.05))


@pytest.mark.parametrize(
    "bad_interface",
    [0, False, [], {}],
    ids=["zero", "false", "empty-list", "empty-dict"],
)
def test_set_ping_interface_rejects_falsy_non_string_without_mutating_state(
    tmp_path: Path, bad_interface: Any
) -> None:
    sched = _make_scheduler(tmp_path)
    sched.set_ping_interface("en0", source_address="192.0.2.10")
    gen_before = sched._binding_generation

    with pytest.raises(ValueError, match="invalid ping interface"):
        sched.set_ping_interface(bad_interface)

    assert sched.ping_interface == "en0"
    assert sched.ping_source_address == "192.0.2.10"
    assert sched._binding_generation == gen_before


@pytest.mark.parametrize("unset", [None, ""], ids=["none", "empty-str"])
def test_set_ping_interface_unset_clears_binding_and_valid_sets_binding(
    tmp_path: Path, unset: str | None
) -> None:
    sched = _make_scheduler(tmp_path)
    sched.set_ping_interface("en0", source_address="192.0.2.10")
    assert sched.ping_interface == "en0"
    assert sched.ping_source_address == "192.0.2.10"

    sched.set_ping_interface(unset)
    assert sched.ping_interface is None
    assert sched.ping_source_address is None
