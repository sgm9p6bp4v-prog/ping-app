"""SQLite persistence layer.

Three tables:
- ``hosts`` (operator-managed via UI / API)
- ``samples`` (one row per ping result; high-volume, append-only, rolling retention)
- ``events`` (state transitions / outages; rolling retention)

Concurrency model:
- All writes go through ``Store.enqueue_sample()`` → buffered, flushed by a
  background task (see :class:`Store.writer_loop`) every ``write_flush_interval_s``
  or when ``write_flush_max_batch`` is reached. Keeps the request hot-path free of
  ``INSERT``s and avoids ``database is locked`` under 254 Hz ping load.
- Reads (hosts CRUD, history) use ``aiosqlite`` connections directly.
- WAL mode + ``PRAGMA synchronous=NORMAL`` for throughput.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import math
import sqlite3
import time
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiosqlite

# ----------------------------------------------------------------------------- schema


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS hosts (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT    NOT NULL,
  address      TEXT    NOT NULL,
  group_name   TEXT    NOT NULL DEFAULT 'default',
  interval_s   REAL    NOT NULL DEFAULT 1.0,
  enabled      INTEGER NOT NULL DEFAULT 1,
  target_version INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS idx_hosts_enabled ON hosts(enabled);

CREATE TABLE IF NOT EXISTS samples (
  host_id  INTEGER NOT NULL,
  ts       TEXT    NOT NULL,
  rtt_ms   REAL,
  success  INTEGER NOT NULL,
  error    TEXT,
  target_version INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (host_id) REFERENCES hosts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_samples_host_ts ON samples(host_id, ts);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);

CREATE TABLE IF NOT EXISTS events (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id  INTEGER NOT NULL,
  ts       TEXT    NOT NULL,
  type     TEXT    NOT NULL,
  message  TEXT,
  target_version INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (host_id) REFERENCES hosts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_host_ts ON events(host_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS host_targets (
  host_id INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  address TEXT NOT NULL,
  changed_at TEXT NOT NULL,
  PRIMARY KEY (host_id, version)
);

CREATE TABLE IF NOT EXISTS groups (
  name       TEXT    PRIMARY KEY,
  enabled    INTEGER NOT NULL DEFAULT 1,
  collapsed  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS group_cidrs (
  group_name TEXT    NOT NULL,
  cidr       TEXT    NOT NULL,
  PRIMARY KEY (group_name, cidr),
  FOREIGN KEY (group_name) REFERENCES groups(name) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS dismissed_suggestions (
  host_id    INTEGER NOT NULL,
  group_name TEXT    NOT NULL,
  PRIMARY KEY (host_id, group_name),
  FOREIGN KEY (host_id) REFERENCES hosts(id) ON DELETE CASCADE,
  FOREIGN KEY (group_name) REFERENCES groups(name) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


# ----------------------------------------------------------------------------- types


# Retention purge deletes in chunks of this many rows per transaction so the
# write lock is released between chunks (see Store._purge_table).
PURGE_CHUNK_ROWS = 50_000

# Single source of truth for the samples/events INSERTs: used by BOTH the
# batched executemany flush path and the per-row FK-violation fallback, so the
# two statements (and their param tuples) can never drift apart.
_SAMPLES_INSERT_SQL = (
    "INSERT INTO samples (host_id, ts, rtt_ms, success, error, target_version) VALUES (?, ?, ?, ?, ?, ?)"
)
_EVENTS_INSERT_SQL = (
    "INSERT INTO events (host_id, ts, type, message, target_version) VALUES (?, ?, ?, ?, ?)"
)
_ENSURE_GROUP = "INSERT OR IGNORE INTO groups (name, enabled, collapsed) VALUES (?, 1, 0)"


def validate_group_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid group name")
    has_control = any(ord(char) < 32 or ord(char) == 127 for char in value)
    if not value.strip() or len(value) > 80 or has_control:
        raise ValueError("invalid group name")
    return value


def _validate_positive_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return float(value)


def _validate_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


async def _ensure_group(db: aiosqlite.Connection, name: str) -> None:
    try:
        validate_group_name(name)
    except ValueError:
        # Older stores may already contain names outside the new write contract.
        async with db.execute("SELECT 1 FROM groups WHERE name = ?", (name,)) as cur:
            if await cur.fetchone() is not None:
                return
        raise
    await db.execute(_ENSURE_GROUP, (name,))


def _sample_params(s: Sample) -> tuple[Any, ...]:
    return (s.host_id, s.ts, s.rtt_ms, int(s.success), s.error, s.target_version)


def _event_params(e: Event) -> tuple[Any, ...]:
    return (e.host_id, e.ts, e.type, e.message, e.target_version)


def utcnow_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _query_ts(dt: datetime) -> str:
    """Format a query bound for comparison against stored (UTC) timestamps.

    Naive datetimes are taken as UTC — ``.astimezone(UTC)`` alone would
    interpret them as server-local time and skew the window (audit fix)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    try:
        dt = dt.astimezone(UTC)
    except OverflowError:
        boundary = datetime.min if dt.utcoffset() > timedelta(0) else datetime.max
        dt = boundary.replace(tzinfo=UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _retention_cutoff(now: datetime, days: int) -> str:
    try:
        cutoff = now - timedelta(days=days)
    except OverflowError:
        cutoff = datetime.min.replace(tzinfo=UTC)
    return cutoff.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class HostCapacityError(ValueError):
    """The configured host roster is full."""


@dataclass(slots=True)
class Host:
    id: int
    name: str
    address: str
    group_name: str
    interval_s: float
    enabled: bool
    created_at: str
    target_version: int = 1

    @classmethod
    def from_row(cls, row: sqlite3.Row | aiosqlite.Row) -> Host:
        return cls(
            id=row["id"],
            name=row["name"],
            address=row["address"],
            group_name=row["group_name"],
            interval_s=row["interval_s"],
            enabled=bool(row["enabled"]),
            created_at=row["created_at"],
            target_version=row["target_version"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "address": self.address,
            "group_name": self.group_name,
            "interval_s": self.interval_s,
            "enabled": self.enabled,
            "created_at": self.created_at,
            "target_version": self.target_version,
        }


@dataclass(slots=True)
class Sample:
    host_id: int
    ts: str
    rtt_ms: float | None
    success: bool
    error: str | None
    target_version: int = 1


@dataclass(slots=True)
class Event:
    host_id: int
    ts: str
    type: str
    message: str | None
    target_version: int = 1


_QueuedSample = tuple[float, Sample]
_QueuedEvent = tuple[float, Event]


@dataclass(slots=True)
class Group:
    name: str
    enabled: bool
    collapsed: bool

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "enabled": self.enabled, "collapsed": self.collapsed}


# ----------------------------------------------------------------------------- store


class Store:
    """Lifecycle: ``await Store.open()`` once at startup, ``await close()`` at shutdown.

    Background writer is started by :meth:`start_writer` and stopped by :meth:`close`.
    """

    def __init__(
        self,
        db_path: Path,
        *,
        flush_interval_s: float = 0.5,
        flush_max_batch: int = 1000,
    ) -> None:
        self.db_path = db_path
        self.flush_interval_s = _validate_positive_float(flush_interval_s, "flush_interval_s")
        self.flush_max_batch = _validate_positive_int(flush_max_batch, "flush_max_batch")
        self._max_buffer = self.flush_max_batch * 8
        self._prefer_events = False
        self._dropped_rows = 0
        self._last_flush: str | None = None
        self._sample_buf: list[_QueuedSample] = []
        self._event_buf: list[_QueuedEvent] = []
        self._inflight: tuple[list[_QueuedSample], list[_QueuedEvent]] = ([], [])
        self._buf_lock = asyncio.Lock()
        self._flush_lock = asyncio.Lock()
        self._writer_task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._flush_failures = 0
        self._write_failed = False

    # ---- lifecycle -----------------------------------------------------------

    async def open(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with self._conn() as db:
            await db.executescript(SCHEMA_SQL)
            await db.execute("BEGIN IMMEDIATE")
            migrated = False
            for table in ("hosts", "samples", "events"):
                async with db.execute(f"PRAGMA table_info({table})") as cur:
                    columns = {row["name"] for row in await cur.fetchall()}
                if "target_version" not in columns:
                    await db.execute(
                        f"ALTER TABLE {table} ADD COLUMN target_version INTEGER NOT NULL DEFAULT 1"
                    )
                    migrated = True
            if migrated:
                # Legacy rows can only be attributed to the address known when the
                # database was upgraded. Subsequent address changes have distinct IDs.
                await db.execute(
                    "INSERT OR IGNORE INTO host_targets (host_id, version, address, changed_at) "
                    "SELECT id, target_version, address, ? FROM hosts",
                    (utcnow_iso(),),
                )
                await db.execute(
                    "INSERT OR IGNORE INTO groups (name, enabled, collapsed) "
                    "SELECT DISTINCT group_name, 1, 0 FROM hosts"
                )
            for table in ("samples", "events"):
                await db.execute(
                    f"CREATE INDEX IF NOT EXISTS idx_{table}_target_ts "
                    f"ON {table}(host_id, target_version, ts)"
                )
            await db.commit()

    async def close(self) -> None:
        if self._writer_task is not None:
            task = self._writer_task
            self._stop.set()
            try:
                await task
            finally:
                self._writer_task = None
        # Bounded by the buffer capacity. On the first failed shutdown write,
        # report the retained backlog instead of silently abandoning it.
        for _ in range(8):
            if not self._backlog():
                break
            await self._flush_now()
            if self._write_failed:
                break
        if self._backlog():
            logging.getLogger(__name__).error("shutdown with %d unwritten rows", self._backlog())
            raise RuntimeError("final database flush failed")

    def _backlog(self) -> int:
        return sum(len(rows) for rows in (self._sample_buf, self._event_buf, *self._inflight))

    def writer_healthy(self) -> bool:
        oldest = min(
            (rows[0][0] for rows in (self._sample_buf, self._event_buf, *self._inflight) if rows),
            default=None,
        )
        return (
            self._writer_task is not None
            and not self._writer_task.done()
            and not self._write_failed
            and self._dropped_rows == 0
            and self._backlog() < self._max_buffer
            and (oldest is None or time.monotonic() - oldest < max(5.0, self.flush_interval_s * 4))
        )

    def writer_status(self) -> dict[str, int | str | None]:
        return {"last_flush": self._last_flush, "backlog": self._backlog(), "dropped": self._dropped_rows}

    def start_writer(self) -> None:
        if self._writer_task is None or self._writer_task.done():
            self._stop.clear()
            self._writer_task = asyncio.create_task(self._writer_loop(), name="store-writer")

    # ---- app settings --------------------------------------------------------

    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        async with self._conn() as db, db.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,),
        ) as cur:
            row = await cur.fetchone()
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        if (
            not isinstance(key, str)
            or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in key)
            or not key.strip()
            or len(key) > 80
        ):
            raise ValueError("invalid setting key")
        if not isinstance(value, str) or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
            raise ValueError("invalid setting value")
        async with self._conn() as db:
            await db.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            await db.commit()

    # ---- connection helper ---------------------------------------------------

    @asynccontextmanager
    async def _conn(self, *, read_only: bool = False) -> AsyncIterator[aiosqlite.Connection]:
        target = self.db_path.resolve().as_uri() + "?mode=ro" if read_only else self.db_path
        db = await aiosqlite.connect(target, uri=read_only)
        try:
            db.row_factory = aiosqlite.Row
            if not read_only:
                await db.execute("PRAGMA journal_mode=WAL")
                await db.execute("PRAGMA synchronous=NORMAL")
            await db.execute("PRAGMA foreign_keys=ON")
            # Explicit busy timeout so short write-lock contention (e.g. the
            # retention purge) waits instead of failing the writer flush.
            await db.execute("PRAGMA busy_timeout=5000")
            yield db
        finally:
            await db.close()

    # ---- hosts CRUD ----------------------------------------------------------

    async def list_hosts(self) -> list[Host]:
        async with (
            self._conn() as db,
            db.execute(
                "SELECT id, name, address, group_name, interval_s, enabled, created_at, target_version "
                "FROM hosts ORDER BY group_name, name"
            ) as cur,
        ):
            rows = await cur.fetchall()
        return [Host.from_row(r) for r in rows]

    async def get_host(self, host_id: int) -> Host | None:
        async with (
            self._conn() as db,
            db.execute(
                "SELECT id, name, address, group_name, interval_s, enabled, created_at, target_version "
                "FROM hosts WHERE id = ?",
                (host_id,),
            ) as cur,
        ):
            row = await cur.fetchone()
        return Host.from_row(row) if row else None

    async def create_host(
        self,
        *,
        name: str,
        address: str,
        group_name: str = "default",
        interval_s: float = 1.0,
        enabled: bool = True,
        max_hosts: int | None = None,
    ) -> Host:
        interval_s = _validate_positive_float(interval_s, "interval_s")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        if max_hosts is not None:
            max_hosts = _validate_positive_int(max_hosts, "max_hosts")
        async with self._conn() as db:
            if max_hosts is not None:
                await db.execute("BEGIN IMMEDIATE")
                async with db.execute("SELECT COUNT(*) FROM hosts") as count:
                    row = await count.fetchone()
                if row is not None and row[0] >= max_hosts:
                    raise HostCapacityError(f"host cap reached ({max_hosts})")
            # Ensure the group row exists so the operator can toggle it later.
            await _ensure_group(db, group_name)
            cur = await db.execute(
                "INSERT INTO hosts (name, address, group_name, interval_s, enabled) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, address, group_name, interval_s, int(enabled)),
            )
            host_id = cur.lastrowid
            await db.execute(
                "INSERT INTO host_targets (host_id, version, address, changed_at) "
                "SELECT id, target_version, address, created_at FROM hosts WHERE id = ?",
                (host_id,),
            )
            async with db.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)) as cur:
                row = await cur.fetchone()
            await db.commit()
        assert row is not None
        return Host.from_row(row)

    # ---- groups --------------------------------------------------------------

    async def list_groups(self) -> list[Group]:
        async with self._conn(read_only=True) as db, db.execute(
            "SELECT name, enabled, collapsed FROM groups ORDER BY name"
        ) as cur:
            rows = await cur.fetchall()
        return [Group(name=r["name"], enabled=bool(r["enabled"]),
                      collapsed=bool(r["collapsed"])) for r in rows]

    async def get_group(self, name: str) -> Group | None:
        async with self._conn() as db, db.execute(
            "SELECT name, enabled, collapsed FROM groups WHERE name = ?", (name,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return Group(name=row["name"], enabled=bool(row["enabled"]),
                     collapsed=bool(row["collapsed"]))

    async def update_group(
        self, name: str, *, enabled: bool | None = None, collapsed: bool | None = None
    ) -> Group | None:
        sets: list[str] = []
        vals: list[Any] = []
        if enabled is not None:
            if not isinstance(enabled, bool):
                raise ValueError("enabled must be a boolean")
            sets.append("enabled = ?")
            vals.append(int(enabled))
        if collapsed is not None:
            if not isinstance(collapsed, bool):
                raise ValueError("collapsed must be a boolean")
            sets.append("collapsed = ?")
            vals.append(int(collapsed))
        if not sets:
            return await self.get_group(name)
        vals.append(name)
        async with self._conn() as db:
            await db.execute("BEGIN IMMEDIATE")
            await _ensure_group(db, name)
            await db.execute(f"UPDATE groups SET {', '.join(sets)} WHERE name = ?", vals)
            await db.commit()
        return await self.get_group(name)

    async def rename_group(self, old_name: str, new_name: str) -> Group | None:
        new_name = validate_group_name(new_name).strip()
        if old_name == new_name:
            return await self.get_group(old_name)
        async with self._conn() as db:
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute(
                "SELECT name, enabled, collapsed FROM groups WHERE name = ?", (old_name,),
            ) as cur:
                old = await cur.fetchone()
            if old is None:
                return None
            async with db.execute(
                "SELECT 1 FROM groups WHERE name = ?", (new_name,),
            ) as cur:
                if await cur.fetchone() is not None:
                    raise ValueError("target group already exists")

            await db.execute(
                "INSERT INTO groups (name, enabled, collapsed) VALUES (?, ?, ?)",
                (new_name, old["enabled"], old["collapsed"]),
            )
            await db.execute(
                "UPDATE hosts SET group_name = ? WHERE group_name = ?",
                (new_name, old_name),
            )
            await db.execute(
                "UPDATE group_cidrs SET group_name = ? WHERE group_name = ?",
                (new_name, old_name),
            )
            await db.execute(
                "UPDATE dismissed_suggestions SET group_name = ? WHERE group_name = ?",
                (new_name, old_name),
            )
            await db.execute("DELETE FROM groups WHERE name = ?", (old_name,))
            await db.commit()
        return await self.get_group(new_name)

    async def delete_group(self, name: str) -> list[int] | None:
        async with self._conn() as db:
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute("SELECT 1 FROM groups WHERE name = ?", (name,)) as cur:
                if await cur.fetchone() is None:
                    return None
            async with db.execute("SELECT id FROM hosts WHERE group_name = ?", (name,)) as cur:
                host_ids = [r["id"] for r in await cur.fetchall()]
            await db.execute("DELETE FROM hosts WHERE group_name = ?", (name,))
            await db.execute("DELETE FROM group_cidrs WHERE group_name = ?", (name,))
            await db.execute("DELETE FROM dismissed_suggestions WHERE group_name = ?", (name,))
            await db.execute("DELETE FROM groups WHERE name = ?", (name,))
            await db.commit()
        return host_ids

    async def list_group_cidrs(self, group_name: str) -> list[str]:
        async with (
            self._conn() as db,
            db.execute(
                "SELECT cidr FROM group_cidrs WHERE group_name = ? ORDER BY cidr",
                (group_name,),
            ) as cur,
        ):
            return [r["cidr"] for r in await cur.fetchall()]

    async def add_group_cidr(self, group_name: str, cidr: str) -> None:
        if (
            not isinstance(cidr, str)
            or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cidr)
            or not cidr.strip()
        ):
            raise ValueError("invalid CIDR")
        try:
            normalized_cidr = str(ipaddress.ip_network(cidr.strip(), strict=False))
        except ValueError as exc:
            raise ValueError(f"invalid CIDR {cidr!r}") from exc
        async with self._conn() as db:
            await db.execute("BEGIN IMMEDIATE")
            await _ensure_group(db, group_name)
            await db.execute(
                "INSERT OR IGNORE INTO group_cidrs (group_name, cidr) VALUES (?, ?)",
                (group_name, normalized_cidr),
            )
            await db.commit()

    async def delete_group_cidr(self, group_name: str, cidr: str) -> bool:
        async with self._conn() as db:
            cur = await db.execute(
                "DELETE FROM group_cidrs WHERE group_name = ? AND cidr = ?",
                (group_name, cidr),
            )
            await db.commit()
            return cur.rowcount > 0

    async def all_group_cidrs(self) -> dict[str, list[str]]:
        """Group-name → list of CIDR strings, for suggestion compute."""
        async with (
            self._conn() as db,
            db.execute(
                "SELECT group_name, cidr FROM group_cidrs ORDER BY group_name, cidr"
            ) as cur,
        ):
            rows = await cur.fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["group_name"], []).append(r["cidr"])
        return out

    async def list_dismissed(self) -> set[tuple[int, str]]:
        async with (
            self._conn() as db,
            db.execute("SELECT host_id, group_name FROM dismissed_suggestions") as cur,
        ):
            return {(r["host_id"], r["group_name"]) for r in await cur.fetchall()}

    async def dismiss_suggestion(self, host_id: int, group_name: str) -> None:
        async with self._conn() as db:
            await db.execute(
                "INSERT OR IGNORE INTO dismissed_suggestions (host_id, group_name) VALUES (?, ?)",
                (host_id, group_name),
            )
            await db.commit()

    async def undismiss_suggestion(self, host_id: int, group_name: str) -> bool:
        async with self._conn() as db:
            cur = await db.execute(
                "DELETE FROM dismissed_suggestions WHERE host_id = ? AND group_name = ?",
                (host_id, group_name),
            )
            await db.commit()
            return cur.rowcount > 0

    async def disabled_group_names(self) -> set[str]:
        async with self._conn() as db, db.execute(
            "SELECT name FROM groups WHERE enabled = 0"
        ) as cur:
            rows = await cur.fetchall()
        return {r["name"] for r in rows}

    # ---- hosts (continued) ---------------------------------------------------

    async def update_host(self, host_id: int, **fields: Any) -> Host | None:
        allowed = {"name", "address", "group_name", "interval_s", "enabled"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return await self.get_host(host_id)
        if "enabled" in fields:
            if not isinstance(fields["enabled"], bool):
                raise ValueError("enabled must be a boolean")
            fields["enabled"] = int(fields["enabled"])
        if "interval_s" in fields:
            fields["interval_s"] = _validate_positive_float(fields["interval_s"], "interval_s")
        async with self._conn() as db:
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)) as cur:
                previous = await cur.fetchone()
            if previous is None:
                return None
            if "group_name" in fields:
                await _ensure_group(db, fields["group_name"])
            if fields.get("address", previous["address"]) != previous["address"]:
                fields["target_version"] = previous["target_version"] + 1
                await db.execute(
                    "INSERT INTO host_targets (host_id, version, address, changed_at) VALUES (?, ?, ?, ?)",
                    (host_id, fields["target_version"], fields["address"], utcnow_iso()),
                )
            assignments = ", ".join(f"{key} = ?" for key in fields)
            await db.execute(f"UPDATE hosts SET {assignments} WHERE id = ?", (*fields.values(), host_id))
            async with db.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)) as cur:
                row = await cur.fetchone()
            await db.commit()
        return Host.from_row(row) if row is not None else None

    async def delete_host(self, host_id: int) -> bool:
        async with self._conn() as db:
            cur = await db.execute("DELETE FROM hosts WHERE id = ?", (host_id,))
            await db.commit()
            return cur.rowcount > 0

    # ---- samples / events ----------------------------------------------------

    async def targets(self, host_id: int) -> list[dict[str, Any]]:
        async with self._conn() as db, db.execute(
            "SELECT version, address, changed_at FROM host_targets WHERE host_id = ? ORDER BY version",
            (host_id,),
        ) as cur:
            return [dict(row) for row in await cur.fetchall()]

    def _can_enqueue(self) -> bool:
        if self._backlog() < self._max_buffer:
            return True
        self._dropped_rows += 1
        if self._dropped_rows == 1:
            logging.getLogger(__name__).error("store backlog limit reached; writer readiness degraded")
        return False

    async def enqueue_sample(self, sample: Sample) -> None:
        async with self._buf_lock:
            if self._can_enqueue():
                self._sample_buf.append((time.monotonic(), sample))

    async def enqueue_event(self, event: Event) -> None:
        async with self._buf_lock:
            if self._can_enqueue():
                self._event_buf.append((time.monotonic(), event))

    async def history(
        self,
        host_id: int,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 10_000,
        target_version: int | None = None,
    ) -> list[dict[str, Any]]:
        limit = _validate_positive_int(limit, "limit")
        if target_version is not None:
            target_version = _validate_positive_int(target_version, "target_version")
        since_ts = _query_ts(since) if since is not None else None
        until_ts = _query_ts(until) if until is not None else None
        if since_ts is not None and until_ts is not None and since_ts > until_ts:
            raise ValueError("since must not be after until")
        params: list[Any] = [host_id, target_version, host_id]
        sql = ("SELECT ts, rtt_ms, success, error, target_version FROM samples "
               "WHERE host_id = ? AND target_version = "
               "COALESCE(?, (SELECT target_version FROM hosts WHERE id = ?))")
        if since_ts is not None:
            sql += " AND ts >= ?"
            params.append(since_ts)
        if until_ts is not None:
            sql += " AND ts <= ?"
            params.append(until_ts)
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(limit)
        async with self._conn() as db, db.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [
            {
                "ts": r["ts"],
                "rtt_ms": r["rtt_ms"],
                "success": bool(r["success"]),
                "error": r["error"],
                "target_version": r["target_version"],
            }
            for r in rows
        ]

    async def events(
        self,
        host_id: int | None = None,
        *,
        limit: int = 200,
        target_version: int | None = None,
    ) -> list[dict[str, Any]]:
        limit = _validate_positive_int(limit, "limit")
        if target_version is not None:
            target_version = _validate_positive_int(target_version, "target_version")
        sql = (
            "SELECT e.id, e.host_id, e.ts, e.type, e.message, e.target_version, t.address AS target_address "
            "FROM events e JOIN hosts h ON h.id = e.host_id "
            "LEFT JOIN host_targets t ON t.host_id = e.host_id AND t.version = e.target_version "
            "WHERE e.target_version = COALESCE(?, h.target_version)"
        )
        params: list[Any] = [target_version]
        if host_id is not None:
            sql += " AND e.host_id = ?"
            params.append(host_id)
        sql += " ORDER BY e.ts DESC LIMIT ?"
        params.append(limit)
        async with self._conn() as db, db.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # ---- writer loop & retention --------------------------------------------

    async def _writer_loop(self) -> None:
        while not self._stop.is_set():
            queued = len(self._sample_buf) + len(self._event_buf)
            if self._write_failed or queued < self.flush_max_batch:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=self.flush_interval_s)
            await self._flush_now()

    async def _flush_now(self) -> None:
        async with self._flush_lock:
            await self._write_batch()

    async def _write_batch(self) -> None:
        async with self._buf_lock:
            sample_limit = self.flush_max_batch
            if self._sample_buf and self._event_buf:
                if sample_limit == 1:
                    sample_limit = int(not self._prefer_events)
                    self._prefer_events = not self._prefer_events
                else:
                    sample_limit -= min(len(self._event_buf), sample_limit // 2)
            queued_samples = self._sample_buf[:sample_limit]
            del self._sample_buf[:len(queued_samples)]
            remaining = self.flush_max_batch - len(queued_samples)
            queued_events = self._event_buf[:remaining]
            del self._event_buf[:len(queued_events)]
            self._inflight = (queued_samples, queued_events)
        if not queued_samples and not queued_events:
            return
        samples = [sample for _, sample in queued_samples]
        events = [event for _, event in queued_events]
        try:
            async with self._conn() as db:
                if samples:
                    await self._insert_samples(db, samples)
                if events:
                    await self._insert_events(db, events)
                await db.commit()
        except sqlite3.IntegrityError:
            # FK violation: a host was deleted while its rows were still
            # buffered. The batched executemany aborts wholesale, which used
            # to poison the entire batch (other hosts' samples included) and
            # drop it after 2 re-queues — fall back to per-row inserts and
            # skip only the violating rows (audit fix).
            try:
                dropped = await self._insert_skipping_violations(samples, events)
            except Exception:
                # The fallback itself failed transiently → normal retry path.
                await self._on_flush_failure()
                return
            if dropped:
                logging.getLogger(__name__).warning(
                    "flush hit FK violations; dropped %d orphaned rows, kept %d",
                    dropped, len(samples) + len(events) - dropped,
                )
        except Exception:
            await self._on_flush_failure()
            return
        self._inflight = ([], [])
        self._last_flush = utcnow_iso()
        self._flush_failures = 0
        self._write_failed = False

    async def _on_flush_failure(self) -> None:
        samples, events = self._inflight
        self._write_failed = True
        self._flush_failures += 1
        if self._flush_failures in {1, 3}:
            logging.getLogger(__name__).exception(
                "flush failed (attempt %d); retaining %d rows", self._flush_failures,
                len(samples) + len(events),
            )
        async with self._buf_lock:
            self._sample_buf[:0] = samples
            self._event_buf[:0] = events
            self._inflight = ([], [])

    async def _insert_skipping_violations(
        self, samples: list[Sample], events: list[Event]
    ) -> int:
        """Per-row insert fallback: skip FK-violating rows, keep the rest.

        Returns the number of dropped rows."""
        dropped = 0
        async with self._conn() as db:
            for s in samples:
                try:
                    await db.execute(_SAMPLES_INSERT_SQL, _sample_params(s))
                except sqlite3.IntegrityError:
                    dropped += 1
            for e in events:
                try:
                    await db.execute(_EVENTS_INSERT_SQL, _event_params(e))
                except sqlite3.IntegrityError:
                    dropped += 1
            await db.commit()
        return dropped

    @staticmethod
    async def _insert_samples(db: aiosqlite.Connection, samples: Iterable[Sample]) -> None:
        await db.executemany(_SAMPLES_INSERT_SQL, [_sample_params(s) for s in samples])

    @staticmethod
    async def _insert_events(db: aiosqlite.Connection, events: Iterable[Event]) -> None:
        await db.executemany(_EVENTS_INSERT_SQL, [_event_params(e) for e in events])

    async def purge(self, *, sample_days: int, event_days: int) -> tuple[int, int]:
        """Delete samples older than ``sample_days`` and events older than
        ``event_days``. Returns ``(samples_deleted, events_deleted)``."""
        sample_days = _validate_positive_int(sample_days, "sample_days")
        event_days = _validate_positive_int(event_days, "event_days")
        now = datetime.now(UTC)
        sample_cutoff = _retention_cutoff(now, sample_days)
        event_cutoff = _retention_cutoff(now, event_days)
        deleted_samples = await self._purge_table("samples", sample_cutoff)
        deleted_events = await self._purge_table("events", event_cutoff)
        return deleted_samples, deleted_events

    async def _purge_table(self, table: str, cutoff: str) -> int:
        """Chunked retention delete.

        A single huge DELETE can hold the write lock past the busy timeout
        and starve the writer into its batch-drop path (audit fix). The
        rowid-subquery form is used because ``DELETE ... LIMIT`` requires
        SQLITE_ENABLE_UPDATE_DELETE_LIMIT, which bundled builds often lack.
        ``table`` is an internal constant, never user input."""
        deleted = 0
        async with self._conn() as db:
            while True:
                cur = await db.execute(
                    f"DELETE FROM {table} WHERE rowid IN "
                    f"(SELECT rowid FROM {table} WHERE ts < ? LIMIT ?)",
                    (cutoff, PURGE_CHUNK_ROWS),
                )
                await db.commit()  # release the write lock between chunks
                deleted += cur.rowcount
                if cur.rowcount < PURGE_CHUNK_ROWS:
                    break
        return deleted
