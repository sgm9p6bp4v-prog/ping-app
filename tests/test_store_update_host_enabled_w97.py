"""Regression tests for Store.update_host enabled boolean validation (W97)."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping.store import Store


@pytest.mark.asyncio
async def test_update_host_rejects_non_bool_enabled(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1", enabled=True)

        for bad in (None, 0, 1, 2, "true", ""):
            with pytest.raises(ValueError, match="enabled must be a boolean"):
                await store.update_host(host.id, enabled=bad)

        unchanged = await store.get_host(host.id)
        assert unchanged is not None
        assert unchanged.enabled is True
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_update_host_accepts_bool_enabled_and_non_enabled_updates(tmp_path: Path) -> None:
    store = Store(tmp_path / "ping.db")
    await store.open()
    try:
        host = await store.create_host(name="gw", address="192.0.2.1", enabled=True)

        disabled = await store.update_host(host.id, enabled=False)
        assert disabled is not None
        assert disabled.enabled is False

        reenabled = await store.update_host(host.id, enabled=True)
        assert reenabled is not None
        assert reenabled.enabled is True

        renamed = await store.update_host(host.id, name="gateway")
        assert renamed is not None
        assert renamed.name == "gateway"
        assert renamed.enabled is True
    finally:
        await store.close()
