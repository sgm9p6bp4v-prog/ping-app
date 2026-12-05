#!/usr/bin/env python3
"""Stage and switch a standalone SQLite backup while its service is stopped."""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import stat
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path

REQUIRED_COLUMNS = {
    "hosts": {"id", "name", "address", "group_name", "enabled", "interval_s", "created_at"},
    "samples": {"host_id", "ts", "rtt_ms", "success", "error"},
    "events": {"id", "host_id", "ts", "type", "message"},
    "groups": {"name", "enabled", "collapsed"},
    "group_cidrs": {"group_name", "cidr"},
    "dismissed_suggestions": {"host_id", "group_name"},
    "app_settings": {"key", "value"},
}


TARGET_TABLES = ("hosts", "samples", "events")
TARGET_COLUMNS = {"host_id", "version", "address", "changed_at"}
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")


def files(db: Path) -> tuple[Path, ...]:
    return (db, *(db.with_name(db.name + suffix) for suffix in SQLITE_SIDECARS))


def _existing_regular_files(db: Path) -> tuple[Path, ...]:
    existing = tuple(path for path in files(db) if os.path.lexists(path))
    if any(not stat.S_ISREG(path.lstat().st_mode) for path in existing):
        raise ValueError("Unexpected SQLite file type")
    return existing


def validate(db: Path) -> None:
    if not db.is_file() or db.is_symlink() or any(os.path.lexists(p) for p in files(db)[1:]):
        raise ValueError("Restore requires a standalone SQLite backup")
    try:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?immutable=1", uri=True)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("SQLite foreign key check failed")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
            columns_by_table = {}
            for table, columns in REQUIRED_COLUMNS.items():
                present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                if table not in tables or not columns <= present:
                    raise ValueError(f"Missing table or columns in {table}")
                columns_by_table[table] = present

            # A legacy backup has no version columns and can be migrated at startup.
            versioned = {table for table in TARGET_TABLES if "target_version" in columns_by_table[table]}
            if not versioned and "host_targets" not in tables:
                return

            target_columns = {row[1] for row in conn.execute("PRAGMA table_info(host_targets)")}
            if versioned != set(TARGET_TABLES) or "host_targets" not in tables or not TARGET_COLUMNS <= target_columns:
                raise ValueError("Incomplete SQLite target history schema")
            if conn.execute("""
                SELECT 1 FROM hosts h WHERE NOT EXISTS (
                    SELECT 1 FROM host_targets t
                    WHERE t.host_id = h.id AND t.version = h.target_version AND t.address = h.address
                ) LIMIT 1
            """).fetchone():
                raise ValueError("SQLite host has no matching current target")
            for table in ("samples", "events"):
                if conn.execute(f"""
                    SELECT 1 FROM {table} m WHERE NOT EXISTS (
                        SELECT 1 FROM host_targets t
                        WHERE t.host_id = m.host_id AND t.version = m.target_version
                    ) LIMIT 1
                """).fetchone():
                    raise ValueError(f"SQLite {table} contain an unknown target")
    except sqlite3.DatabaseError as exc:
        raise ValueError("Invalid SQLite backup") from exc


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy_owned(src: Path, dest: Path) -> None:
    shutil.copy2(src, dest)
    original = src.stat()
    if os.geteuid() == 0:
        os.chown(dest, original.st_uid, original.st_gid)
    with dest.open("rb") as fp:
        os.fsync(fp.fileno())


def _replace_generation(active: Path, staged: Path, workspace: Path) -> None:
    """Switch the database last and undo sidecar changes if the switch fails."""
    displaced = workspace / "displaced"
    displaced.mkdir()
    with ExitStack() as undo:
        for sidecar in _existing_regular_files(active):
            if sidecar == active:
                continue
            previous = displaced / sidecar.name
            os.replace(sidecar, previous)
            undo.callback(os.replace, previous, sidecar)
        for path, sidecar in zip(files(staged)[1:], files(active)[1:], strict=True):
            if path.exists():
                os.replace(path, sidecar)
                undo.callback(sidecar.unlink)
        os.replace(staged, active)
        undo.pop_all()
    _sync_directory(active.parent)


def activate(backup: Path, active: Path, rollback: Path) -> None:
    """Operator has stopped the service and owns the target directory."""
    if active.parent.is_symlink() or rollback.parent.is_symlink():
        raise ValueError("Parent directory must not be a symlink")
    if backup.resolve() == active.resolve() or rollback.parent.resolve() != active.parent.resolve():
        raise ValueError("Backup must be distinct and rollback must be beside the active DB")
    validate(backup)
    original = active.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise ValueError("Active DB must be a regular file")
    if os.path.samestat(backup.stat(), original):
        raise ValueError("Backup must be distinct from the active DB")
    original_paths = _existing_regular_files(active)
    if os.path.lexists(rollback):
        raise FileExistsError(f"Rollback directory already exists: {rollback}")
    with tempfile.TemporaryDirectory(dir=active.parent, prefix=".restore-") as temp:
        workspace = Path(temp)
        staged = workspace / "candidate.db"
        shutil.copyfile(backup, staged)
        validate(staged)
        os.chmod(staged, stat.S_IMODE(original.st_mode))
        if os.geteuid() == 0:
            os.chown(staged, original.st_uid, original.st_gid)
        with staged.open("rb") as fp:
            os.fsync(fp.fileno())

        saved = workspace / "saved"
        saved.mkdir(mode=0o700)
        for src in original_paths:
            _copy_owned(src, saved / src.name)
        _sync_directory(saved)
        # Publish only a complete rollback copy, before touching the active set.
        os.rename(saved, rollback)
        _sync_directory(workspace)
        _sync_directory(rollback.parent)
        _replace_generation(active, staged, workspace)


def rollback_to(active: Path, rollback: Path) -> None:
    """Restore the saved generation while both services are stopped."""
    if active.parent.is_symlink() or rollback.parent.is_symlink():
        raise ValueError("Parent directory must not be a symlink")
    if rollback.is_symlink() or not rollback.is_dir():
        raise ValueError("Rollback directory must be a regular directory")
    if rollback.parent.resolve() != active.parent.resolve():
        raise ValueError("Rollback directory must be beside the active DB")
    saved = rollback / active.name
    if not saved.is_file() or saved.is_symlink():
        raise ValueError("Missing rollback database")
    saved_paths = _existing_regular_files(saved)
    _existing_regular_files(active)
    with tempfile.TemporaryDirectory(dir=active.parent, prefix=".restore-") as temp:
        workspace = Path(temp)
        staged = workspace / "candidate"
        staged.mkdir()
        for src in saved_paths:
            _copy_owned(src, staged / src.name)
        _replace_generation(active, staged / active.name, workspace)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("backup", type=Path)
    install = sub.add_parser("activate")
    install.add_argument("backup", type=Path)
    back = sub.add_parser("rollback")
    for action in (install, back):
        action.add_argument("active", type=Path)
        action.add_argument("rollback_dir", type=Path)
        action.add_argument("--service-stopped", action="store_true", required=True)
    args = parser.parse_args()
    if args.action == "verify":
        validate(args.backup)
    elif args.action == "activate":
        activate(args.backup, args.active, args.rollback_dir)
    else:
        rollback_to(args.active, args.rollback_dir)
    print(f"SQLite restore {args.action}: OK")


if __name__ == "__main__":
    main()
