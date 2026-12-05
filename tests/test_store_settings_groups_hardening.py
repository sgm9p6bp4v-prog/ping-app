"""Hardening tests for Store group-name, app-settings, CIDR, and group-flag validation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from netping.store import Store, validate_group_name


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    s = Store(tmp_path / "ping.db", flush_interval_s=0.05)
    await s.open()
    yield s
    await s.close()


@pytest.mark.parametrize("bad_name", [None, 123, ["ops"]])
def test_validate_group_name_rejects_non_string_with_value_error(bad_name: Any) -> None:
    with pytest.raises(ValueError, match="group name"):
        validate_group_name(bad_name)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_key", ["", "   ", "k\n", "k\r\n", "k\x00", "k" * 81, 123])
async def test_set_setting_rejects_invalid_key(store: Store, bad_key: Any) -> None:
    with pytest.raises(ValueError, match="setting key"):
        await store.set_setting(bad_key, "ok")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_value", ["v\r\n", "v\n", "v\x00", "v\x7f", 123])
async def test_set_setting_rejects_invalid_value(store: Store, bad_value: Any) -> None:
    with pytest.raises(ValueError, match="setting value"):
        await store.set_setting("ping_interface", bad_value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_cidr",
    ["", "   ", "not-a-cidr", "10.0.0.0/99", "10.0.0.0/24\r\n", "10.0.0.0/24\n", 123],
)
async def test_add_group_cidr_rejects_invalid_cidr(store: Store, bad_cidr: Any) -> None:
    with pytest.raises(ValueError, match="CIDR"):
        await store.add_group_cidr("ops", bad_cidr)
    assert await store.list_group_cidrs("ops") == []


@pytest.mark.asyncio
async def test_add_group_cidr_normalizes_host_bits(store: Store) -> None:
    await store.add_group_cidr("ops", "10.0.0.5/24")
    assert await store.list_group_cidrs("ops") == ["10.0.0.0/24"]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_flag", [1, 0, "1", "0"])
async def test_update_group_rejects_non_bool_flags(store: Store, bad_flag: Any) -> None:
    with pytest.raises(ValueError, match="enabled"):
        await store.update_group("ops", enabled=bad_flag)
    with pytest.raises(ValueError, match="collapsed"):
        await store.update_group("ops", collapsed=bad_flag)
