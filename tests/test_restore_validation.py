import os
import sqlite3
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

from netping.store import SCHEMA_SQL


@pytest.fixture
def restore():
    spec = spec_from_file_location(
        "restore_db", Path(__file__).resolve().parents[1] / "tools/restore_db.py",
    )
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create_backup(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("INSERT INTO hosts(id, name, address) VALUES (1, 'fixture', '192.0.2.1')")
        conn.execute(
            "INSERT INTO host_targets VALUES (1, 1, '192.0.2.1', '2026-01-01T00:00:00Z')",
        )


@pytest.mark.parametrize(
    ("statement", "error"),
    [
        ("UPDATE hosts SET address = '192.0.2.2'", "no matching current target"),
        (
            "INSERT INTO samples(host_id, ts, success, target_version) VALUES (1, 't', 1, 99)",
            "samples contain an unknown target",
        ),
        (
            "INSERT INTO events(host_id, ts, type, target_version) VALUES (1, 't', 'up', 99)",
            "events contain an unknown target",
        ),
        ("UPDATE host_targets SET host_id = 99", "foreign key check failed"),
        ("DROP TABLE host_targets", "Incomplete SQLite target history schema"),
    ],
)
def test_verify_rejects_broken_backup(restore, tmp_path, statement, error):
    backup = tmp_path / "backup.db"
    create_backup(backup)
    restore.validate(backup)
    with closing(sqlite3.connect(backup)) as conn, conn:
        conn.execute(statement)
    with pytest.raises(ValueError, match=error):
        restore.validate(backup)


def test_verify_preserves_support_for_unversioned_backup(restore, tmp_path):
    backup = tmp_path / "legacy.db"
    create_backup(backup)
    with closing(sqlite3.connect(backup)) as conn, conn:
        conn.execute("DROP TABLE host_targets")
        for table in ("hosts", "samples", "events"):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN target_version")
    restore.validate(backup)


def test_activate_checks_for_journal_and_keeps_sidecars_if_swap_fails(
    restore, tmp_path, monkeypatch,
):
    backup = tmp_path / "backup.db"
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    create_backup(backup)
    create_backup(active)
    original = active.read_bytes()

    journal = tmp_path / "backup.db-journal"
    journal.write_bytes(b"unfinished transaction")
    with pytest.raises(ValueError, match="standalone SQLite backup"):
        restore.activate(backup, active, rollback)
    assert active.read_bytes() == original
    assert not rollback.exists()
    journal.unlink()

    sidecar = tmp_path / "active.db-wal"
    sidecar.write_bytes(b"existing active WAL")

    def fail_swap(*_):
        raise OSError("injected replacement failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_swap)
        with pytest.raises(OSError, match="replacement failure"):
            restore.activate(backup, active, rollback)
    assert active.read_bytes() == original
    assert sidecar.read_bytes() == b"existing active WAL"
    assert (rollback / sidecar.name).read_bytes() == sidecar.read_bytes()
