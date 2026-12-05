"""Regression tests for OSError and type safety in netping.app._read_release_id."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from netping import app as app_mod


def test_read_release_id_handles_oserror_during_path_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    too_long = tmp_path / ("x" * 5000)
    assert app_mod._read_release_id(too_long) == "source"

    target = tmp_path / "release-id"
    target.write_text("2026.12.05-rc1\n", encoding="utf-8")

    def _raise_permission_error(_self: Path) -> bool:
        raise PermissionError("permission denied")

    monkeypatch.setattr(Path, "is_file", _raise_permission_error)
    assert app_mod._read_release_id(target) == "source"


@pytest.mark.parametrize("bad_path", [None, "release-id", 123])
def test_read_release_id_rejects_non_path_input(bad_path: Any) -> None:
    assert app_mod._read_release_id(bad_path) == "source"


def test_read_release_id_happy_path_and_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing-release"
    assert app_mod._read_release_id(missing) == "source"

    valid = tmp_path / "release-id"
    valid.write_text("2026.12.06-w81\n", encoding="utf-8")
    assert app_mod._read_release_id(valid) == "2026.12.06-w81"
