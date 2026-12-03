"""Offline regression of production store, process and access boundaries."""
import asyncio
import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from netping import pinger
from netping.access import AccessBoundary, parse_origin
from netping.store import Event, Sample, Store, utcnow_iso


def test_proxy_origin_does_not_inherit_the_upstream_plain_http_scheme():
    policy = AccessBoundary(None, proxy_token="fixture", origins=["https://proxy.invalid"])
    for kind, scheme in (("http", "http"), ("websocket", "ws")):
        scope = {"type": kind, "scheme": scheme, "path": "/api/hosts",
                 "client": ("192.0.2.1", 1234)}
        headers = [(b"host", b"proxy.invalid"), (b"x-ping-proxy-token", b"fixture")]
        assert policy._allowed({**scope, "headers": headers})
        assert policy._allowed({**scope, "headers": [*headers, (b"origin", b"https://proxy.invalid")]})
        for origin in (b"http://proxy.invalid", b"https://proxy.invalid:9443", b"https://else.invalid"):
            assert not policy._allowed({**scope, "headers": [*headers, (b"origin", origin)]})
    assert parse_origin("http://proxy.invalid:") is None
    assert parse_origin("https://proxy.invalid\\foo") is None


@pytest.mark.parametrize("platform_name", ["Linux", "Windows"])
async def test_cancellation_during_spawn_keeps_child_owned(monkeypatch, platform_name):
    entered = asyncio.Event()
    spawned = asyncio.Event()
    calls = []

    class Child:
        returncode = None

        def kill(self):
            calls.append("kill")
            self.returncode = -9

        async def communicate(self):
            return b"", b""

        async def wait(self):
            calls.append("wait")

    async def spawn(*args, **kwargs):
        entered.set()
        await spawned.wait()
        return Child()

    monkeypatch.setattr(pinger.platform, "system", lambda: platform_name)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(pinger.do_ping("192.0.2.1"))
    await entered.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    spawned.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == ["kill", "wait"]


async def test_write_failures_retain_rows_and_health_observes_overflow(tmp_path, monkeypatch):
    store = Store(tmp_path / "store.db", flush_max_batch=1)
    await store.open()
    host = await store.create_host(name="synthetic", address="192.0.2.1")
    original_insert = Store._insert_samples
    await store.enqueue_sample(Sample(host.id, utcnow_iso(), 1.0, True, None))
    await store.enqueue_event(Event(host.id, utcnow_iso(), "outage_start", "synthetic"))

    async def fail(*args):
        raise sqlite3.OperationalError("fixture")

    # Part of the same offline persistence test is repeated while reads work.
    with monkeypatch.context() as patch:
        patch.setattr(Store, "_insert_samples", staticmethod(fail))
        patch.setattr(Store, "_insert_events", staticmethod(fail))
        for _ in range(4):
            await store._flush_now()
        assert len(await store.list_hosts()) == 1
        assert store.writer_status() == {"last_flush": None, "backlog": 2, "dropped": 0}
        with pytest.raises(RuntimeError, match="final database flush failed"):
            await store.close()
    assert Store._insert_samples is original_insert
    await store._flush_now()
    assert store.writer_status()["backlog"] == 1
    await store.close()
    assert len(await store.history(host.id)) == len(await store.events()) == 1
    assert store.writer_status()["last_flush"]

    for _ in range(9):
        await store.enqueue_sample(Sample(host.id, utcnow_iso(), 1.0, True, None))
    assert store.writer_status()["dropped"] == 1
    store.start_writer()
    assert not store.writer_healthy()
    await store.close()
    assert store.writer_status()["backlog"] == 0
    assert store.writer_status()["dropped"] == 1


async def test_restore_wal_snapshot_and_rollback(tmp_path):
    script = Path(__file__).resolve().parents[1] / "tools/restore_db.py"
    spec = importlib.util.spec_from_file_location("restore_db", script)
    restore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(restore)

    active, source, snapshot = (tmp_path / name for name in ("active.db", "source.db", "snapshot.db"))
    for path, name in ((active, "before"), (source, "next")):
        store = Store(path)
        await store.open()
        await store.create_host(name=name, address="192.0.2.1")
    with closing(sqlite3.connect(source)) as handle, closing(sqlite3.connect(snapshot)) as output:
        handle.execute("PRAGMA wal_autocheckpoint=0")
        handle.execute("UPDATE hosts SET name='next-from-wal'")
        handle.commit()
        assert Path(str(source) + "-wal").stat().st_size > 32
        handle.backup(output)
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"fixture")
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        restore.activate(broken, active, tmp_path / "unused")

    # Simulate residual sidecars from the previous inactive environment.
    for suffix in ("-wal", "-shm"):
        Path(str(active) + suffix).write_bytes(b"residual")
    rollback = tmp_path / "restore-old"
    restore.activate(snapshot, active, rollback)
    assert not Path(str(active) + "-wal").exists()
    assert (rollback / "active.db-wal").read_bytes() == b"residual"
    with closing(sqlite3.connect(active)) as conn:
        assert conn.execute("SELECT name FROM hosts").fetchone() == ("next-from-wal",)
    restore.rollback_to(active, rollback)
    assert Path(str(active) + "-wal").read_bytes() == b"residual"
    assert active.read_bytes() == (rollback / "active.db").read_bytes()
    assert active.stat().st_ino != (rollback / "active.db").stat().st_ino
