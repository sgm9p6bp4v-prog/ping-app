#!/usr/bin/env python3
"""Stage and switch a standalone SQLite backup while its service is stopped."""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing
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


def files(db: Path) -> tuple[Path, ...]:
    return (db, Path(str(db) + "-wal"), Path(str(db) + "-shm"))


def validate(db: Path) -> None:
    if not db.is_file() or db.is_symlink() or any(os.path.lexists(p) for p in files(db)[1:]):
        raise ValueError("Restore requires a standalone SQLite backup")
    with closing(sqlite3.connect(db.resolve().as_uri() + "?immutable=1", uri=True)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite foreign key check failed")
        for table, columns in REQUIRED_COLUMNS.items():
            present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not columns <= present:
                raise ValueError(f"Missing columns in {table}")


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


def activate(backup: Path, active: Path, rollback: Path) -> None:
    """Operator has stopped the service and owns the target directory."""
    if backup.resolve() == active.resolve() or rollback.parent.resolve() != active.parent.resolve():
        raise ValueError("Backup must be distinct and rollback must be beside the active DB")
    validate(backup)
    original = active.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise ValueError("Active DB must be a regular file")
    rollback.mkdir(mode=0o700)
    original_paths = tuple(p for p in files(active) if os.path.lexists(p))
    for src in original_paths:
        if not stat.S_ISREG(src.lstat().st_mode):
            raise ValueError("Unexpected SQLite file type")
        _copy_owned(src, rollback / src.name)
    with tempfile.TemporaryDirectory(dir=rollback) as temp:
        staged = Path(temp) / "candidate.db"
        shutil.copyfile(backup, staged)
        validate(staged)
        os.chmod(staged, stat.S_IMODE(original.st_mode))
        if os.geteuid() == 0:
            os.chown(staged, original.st_uid, original.st_gid)
        with staged.open("rb") as fp:
            os.fsync(fp.fileno())
        _sync_directory(rollback)
        _sync_directory(rollback.parent)
        # A complete rollback copy is durable before modifying the active set.
        for sidecar in original_paths[1:]:
            sidecar.unlink()
        os.replace(staged, active)
        _sync_directory(active.parent)


def rollback_to(active: Path, rollback: Path) -> None:
    """Restore the saved generation while both services are stopped."""
    saved = rollback / active.name
    if not saved.is_file() or saved.is_symlink():
        raise ValueError("Missing rollback database")
    for src in files(saved):
        if os.path.lexists(src) and not stat.S_ISREG(src.lstat().st_mode):
            raise ValueError("Unexpected rollback file type")
    with tempfile.TemporaryDirectory(dir=rollback) as temp:
        staged_dir = Path(temp)
        for src in files(saved):
            if src.exists():
                _copy_owned(src, staged_dir / src.name)
        for sidecar in files(active)[1:]:
            sidecar.unlink(missing_ok=True)
        for src in reversed(files(staged_dir / active.name)):
            if src.exists():
                os.replace(src, active.with_name(src.name))
        _sync_directory(active.parent)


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
