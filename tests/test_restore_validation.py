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


@pytest.mark.parametrize("saved_has_wal", [False, True])
def test_rollback_keeps_active_generation_when_database_swap_fails(
    restore, tmp_path, monkeypatch, saved_has_wal,
):
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    rollback.mkdir()
    active.write_bytes(b"active DB")
    (rollback / active.name).write_bytes(b"saved DB")
    wal = active.with_name(active.name + "-wal")
    wal.write_bytes(b"active WAL")
    if saved_has_wal:
        (rollback / wal.name).write_bytes(b"saved WAL")
    replace = os.replace

    def fail_db_swap(src, dest):
        if dest == active:
            raise OSError("injected replacement failure")
        replace(src, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_db_swap)
        with pytest.raises(OSError, match="replacement failure"):
            restore.rollback_to(active, rollback)
    assert active.read_bytes() == b"active DB"
    assert wal.read_bytes() == b"active WAL"

    restore.rollback_to(active, rollback)
    assert active.read_bytes() == b"saved DB"
    if saved_has_wal:
        assert wal.read_bytes() == b"saved WAL"
        assert (rollback / wal.name).read_bytes() == b"saved WAL"
    else:
        assert not wal.exists()


def test_rollback_rejects_nonregular_sidecar_before_touching_active_files(restore, tmp_path):
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    rollback.mkdir()
    active.write_bytes(b"active DB")
    (rollback / active.name).write_bytes(b"saved DB")
    wal = active.with_name(active.name + "-wal")
    wal.write_bytes(b"active WAL")
    active.with_name(active.name + "-shm").mkdir()

    with pytest.raises(ValueError, match="Unexpected SQLite file type"):
        restore.rollback_to(active, rollback)
    assert active.read_bytes() == b"active DB"
    assert wal.read_bytes() == b"active WAL"


def test_failed_snapshot_copy_can_retry_with_the_same_rollback_path(
    restore, tmp_path, monkeypatch,
):
    backup = tmp_path / "backup.db"
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    create_backup(backup)
    create_backup(active)
    with closing(sqlite3.connect(backup)) as conn, conn:
        conn.execute("UPDATE hosts SET name = 'restored'")
    original = active.read_bytes()
    wal = active.with_name(active.name + "-wal")
    wal.write_bytes(b"old WAL")
    copy_owned = restore._copy_owned

    def fail_copy(src, dest):
        if src == wal:
            raise OSError("snapshot copy interrupted")
        copy_owned(src, dest)

    with monkeypatch.context() as patch:
        patch.setattr(restore, "_copy_owned", fail_copy)
        with pytest.raises(OSError, match="snapshot copy interrupted"):
            restore.activate(backup, active, rollback)
    assert active.read_bytes() == original
    assert wal.read_bytes() == b"old WAL"
    assert not rollback.exists()

    restore.activate(backup, active, rollback)
    assert active.read_bytes() == backup.read_bytes()
    assert not wal.exists()
    assert (rollback / active.name).read_bytes() == original
    assert (rollback / wal.name).read_bytes() == b"old WAL"


def test_activate_keeps_original_generation_when_detaching_sidecar_fails(
    restore, tmp_path, monkeypatch,
):
    backup = tmp_path / "backup.db"
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    create_backup(backup)
    create_backup(active)
    with closing(sqlite3.connect(backup)) as conn, conn:
        conn.execute("UPDATE hosts SET name = 'restored'")
    wal, shm = restore.files(active)[1:3]
    wal.write_bytes(b"current WAL")
    shm.write_bytes(b"current SHM")
    original = active.read_bytes()
    replace = os.replace
    unlink = Path.unlink

    def fail_move(src, dest):
        if src == shm:
            raise OSError("sidecar move interrupted")
        return replace(src, dest)

    def fail_removal(path, *args, **kwargs):
        if path == shm:
            raise OSError("sidecar move interrupted")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "replace", fail_move)
    monkeypatch.setattr(Path, "unlink", fail_removal)
    with pytest.raises(OSError, match="sidecar move interrupted"):
        restore.activate(backup, active, rollback)
    assert active.read_bytes() == original
    assert wal.read_bytes() == b"current WAL"
    assert shm.read_bytes() == b"current SHM"
    assert (rollback / active.name).read_bytes() == original


@pytest.mark.parametrize("active_has_shm", [False, True])
def test_failed_rollback_sidecar_install_preserves_the_active_generation(
    restore, tmp_path, monkeypatch, active_has_shm,
):
    active = tmp_path / "active.db"
    rollback = tmp_path / "rollback"
    rollback.mkdir()
    active.write_bytes(b"active DB")
    wal, shm, journal = restore.files(active)[1:]
    wal.write_bytes(b"active WAL")
    if active_has_shm:
        shm.write_bytes(b"active SHM")
    (rollback / active.name).write_bytes(b"saved DB")
    (rollback / shm.name).write_bytes(b"saved SHM")
    (rollback / journal.name).write_bytes(b"saved journal")
    replace = os.replace

    def fail_install(src, dest):
        if dest == journal:
            raise OSError("sidecar install interrupted")
        return replace(src, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_install)
        with pytest.raises(OSError, match="sidecar install interrupted"):
            restore.rollback_to(active, rollback)
    assert active.read_bytes() == b"active DB"
    assert wal.read_bytes() == b"active WAL"
    if active_has_shm:
        assert shm.read_bytes() == b"active SHM"
    else:
        assert not shm.exists()
    assert not journal.exists()

    restore.rollback_to(active, rollback)
    assert active.read_bytes() == b"saved DB"
    assert not wal.exists()
    assert shm.read_bytes() == b"saved SHM"
    assert journal.read_bytes() == b"saved journal"


def test_activate_rejects_backup_hardlinked_to_active_db(restore, tmp_path):
    active = tmp_path / "active.db"
    backup = tmp_path / "backup.db"
    rollback = tmp_path / "rollback"
    create_backup(active)
    backup.hardlink_to(active)
    wal = active.with_name(active.name + "-wal")
    wal.write_bytes(b"newer data not present in the hardlinked file")

    with pytest.raises(ValueError, match="Backup must be distinct"):
        restore.activate(backup, active, rollback)
    assert backup.samefile(active)
    assert wal.exists()
    assert not rollback.exists()
