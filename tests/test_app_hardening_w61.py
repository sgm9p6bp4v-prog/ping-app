"""Hardening tests for netping.app release-id, purge-loop validation, and static nosniff header."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from netping import app as app_mod
from netping.app import NoCacheStaticFiles, _purge_loop


def test_read_release_id_rejects_symlink_control_chars_and_oversized(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET_RELEASE\n", encoding="utf-8")
    symlink_release = tmp_path / "release-id"
    symlink_release.symlink_to(secret)

    assert hasattr(app_mod, "_read_release_id")
    assert app_mod._read_release_id(symlink_release) == "source"

    empty_release = tmp_path / "empty-release"
    empty_release.write_text("   \n", encoding="utf-8")
    assert app_mod._read_release_id(empty_release) == "source"

    ctrl_release = tmp_path / "ctrl-release"
    ctrl_release.write_text("v1.0\x00evil\n", encoding="utf-8")
    assert app_mod._read_release_id(ctrl_release) == "source"

    long_release = tmp_path / "long-release"
    long_release.write_text("v" * 200 + "\n", encoding="utf-8")
    assert app_mod._read_release_id(long_release) == "source"

    valid_release = tmp_path / "valid-release"
    valid_release.write_text("2026.12.05-rc1\n", encoding="utf-8")
    assert app_mod._read_release_id(valid_release) == "2026.12.05-rc1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sample_days, event_days",
    [
        (0, 7),
        (-1, 7),
        (True, 7),
        (7, 0),
        (7, -5),
        (7, False),
        (1.5, 7),
        (7, "7"),
    ],
)
async def test_purge_loop_rejects_invalid_retention_days_before_sleeping(
    monkeypatch: pytest.MonkeyPatch, sample_days: Any, event_days: Any
) -> None:
    class _SleepCalled(BaseException):
        pass

    async def _forbidden_sleep(_seconds: float) -> None:
        raise _SleepCalled("asyncio.sleep must not be called for invalid retention days")

    monkeypatch.setattr(app_mod.asyncio, "sleep", _forbidden_sleep)
    fake_store = AsyncMock()

    with pytest.raises(ValueError):
        await _purge_loop(fake_store, sample_days, event_days)


@pytest.mark.asyncio
async def test_no_cache_static_files_sets_nosniff_and_no_cache(tmp_path: Path) -> None:
    (tmp_path / "app.js").write_text("console.log('ok');\n", encoding="utf-8")
    test_app = FastAPI()
    test_app.mount("/", NoCacheStaticFiles(directory=tmp_path, html=True), name="static")

    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/app.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers.get("x-content-type-options") == "nosniff"
