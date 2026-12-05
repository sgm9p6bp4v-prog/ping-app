"""Hardening tests for tools/restore_db.py rollback confinement, symlink safety, and error normalization."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

from netping.store import SCHEMA_SQL


@pytest.fixture
def restore():
    spec = spec_from_file_location(
        "restore_db_hardening_under_test",
        Path(__file__).resolve().parents[1] / "tools" / "restore_db.py",
    )
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create_valid_db(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("INSERT INTO hosts(id, name, address) VALUES (1, 'fixture', '192.0.2.1')")
        conn.execute(
            "INSERT INTO host_targets VALUES (1, 1, '192.0.2.1', '2026-01-01T00:00:00Z')",
        )


def test_rollback_to_rejects_symlink_rollback_directory(restore, tmp_path: Path) -> None:
    active = tmp_path / "active.db"
    active.write_bytes(b"active DB")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / active.name).write_bytes(b"evil DB")
    sym_rollback = tmp_path / "rollback"
    sym_rollback.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="Rollback directory"):
        restore.rollback_to(active, sym_rollback)

    assert active.read_bytes() == b"active DB"


def test_rollback_to_rejects_rollback_directory_outside_active_parent(
    restore, tmp_path: Path
) -> None:
    db_dir = tmp_path / "db_dir"
    other_dir = tmp_path / "other_dir"
    db_dir.mkdir()
    other_dir.mkdir()
    active = db_dir / "active.db"
    active.write_bytes(b"active DB")
    foreign_rollback = other_dir / "rollback"
    foreign_rollback.mkdir()
    (foreign_rollback / active.name).write_bytes(b"foreign DB")

    with pytest.raises(ValueError, match="beside the active DB"):
        restore.rollback_to(active, foreign_rollback)

    assert active.read_bytes() == b"active DB"


def test_activate_rejects_symlink_active_parent_directory(restore, tmp_path: Path) -> None:
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    sym_dir = tmp_path / "sym_dir"
    sym_dir.symlink_to(real_dir, target_is_directory=True)

    backup = tmp_path / "backup.db"
    _create_valid_db(backup)
    real_active = real_dir / "active.db"
    _create_valid_db(real_active)
    original = real_active.read_bytes()

    with pytest.raises(ValueError, match="symlink"):
        restore.activate(backup, sym_dir / "active.db", sym_dir / "rollback")

    assert real_active.read_bytes() == original
    assert not (real_dir / "rollback").exists()


def test_rollback_to_rejects_symlink_active_parent_directory(restore, tmp_path: Path) -> None:
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    sym_dir = tmp_path / "sym_dir"
    sym_dir.symlink_to(real_dir, target_is_directory=True)

    real_active = real_dir / "active.db"
    real_active.write_bytes(b"active DB")
    real_rollback = real_dir / "rollback"
    real_rollback.mkdir()
    (real_rollback / "active.db").write_bytes(b"saved DB")

    with pytest.raises(ValueError, match="symlink"):
        restore.rollback_to(sym_dir / "active.db", sym_dir / "rollback")

    assert real_active.read_bytes() == b"active DB"


def test_validate_raises_value_error_for_corrupt_non_sqlite_file(
    restore, tmp_path: Path
) -> None:
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is definitely not a sqlite database header")

    with pytest.raises(ValueError, match="SQLite"):
        restore.validate(corrupt)
