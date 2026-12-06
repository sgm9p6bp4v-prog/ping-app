"""Regression tests for Store.create_host enabled boolean validation (W98)."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping.store import Store


@pytest.mark.asyncio
async def test_create_host_rejects_non_bool_enabled(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        for bad in (None, 0, 1, 2, "true", ""):
            with pytest.raises(ValueError, match="enabled must be a boolean"):
                await store.create_host(
                    name="gw",
                    address="192.0.2.1",
                    group_name="lan",
                    enabled=bad,  # type: ignore[arg-type]
                )

        assert await store.list_hosts() == []
        assert await store.get_group("lan") is None
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_create_host_accepts_bool_and_default_enabled(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        default_host = await store.create_host(name="gw-default", address="192.0.2.1")
        assert default_host.enabled is True

        enabled_host = await store.create_host(
            name="gw-on", address="192.0.2.2", enabled=True
        )
        assert enabled_host.enabled is True

        disabled_host = await store.create_host(
            name="gw-off", address="192.0.2.3", enabled=False
        )
        assert disabled_host.enabled is False
    finally:
        await store.close()
