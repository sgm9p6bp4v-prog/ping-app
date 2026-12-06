"""Async ping engine.

One ``PingScheduler`` runs per ``Store``. It owns:
- one asyncio task per active host (``_host_loop``), pacing at ``host.interval_s``
- a global ``Semaphore`` capping concurrent subprocesses (PRD §4.1)
- a small initial jitter so 254 hosts do not start their pings at the same
  millisecond after enable()

It writes results into the ``Store`` via ``enqueue_sample`` (no DB on the hot
path) and broadcasts via the ``WebSocketHub`` if one is registered.

The scheduler is OS-aware: on macOS dev, ``ping -c 1 -W 2`` uses milliseconds
(known macOS quirk — see ``tests/test_parser.py``). At runtime on Linux the
``-W`` value means seconds. ``build_ping_command`` documents which path is
taken.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import math
import os
import platform
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .parser import parse_ping_output
from .store import Event, Host, Sample, Store, utcnow_iso

log = logging.getLogger(__name__)

# Three consecutive failures = outage_start; one success after that = outage_end.
OUTAGE_THRESHOLD_FAILS = 3

Broadcaster = Callable[[dict], Awaitable[None]]
SampleObserver = Callable[[int], None]


@dataclass(slots=True)
class _OutageState:
    target_version: int = 1
    """Per-host outage detection state (see PingScheduler._outage_state)."""

    fail_streak: int = 0
    in_outage: bool = False


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)"
    r"(\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$"
)
_SAFE_SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _has_unsafe_chars(value: str) -> bool:
    return any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in value)


def _is_finite_number(value: int | float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_ping_host(host: str) -> str:
    if not isinstance(host, str) or not host or host.startswith("-") or _has_unsafe_chars(host):
        raise ValueError("invalid ping host")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if _HOSTNAME_RE.fullmatch(host):
            return host
        raise ValueError("invalid ping host") from None
    scope = getattr(addr, "scope_id", None)
    if scope and not _SAFE_SCOPE_RE.fullmatch(scope):
        raise ValueError("invalid ping host")
    return host


def _validate_ping_interface(interface: str | None) -> str | None:
    if interface is None:
        return None
    if (
        not isinstance(interface, str)
        or not interface
        or interface.startswith("-")
        or _has_unsafe_chars(interface)
        or "/" in interface
        or "\\" in interface
    ):
        raise ValueError("invalid ping interface")
    return interface


def _validate_source_address(source_address: str | None) -> str | None:
    if source_address is None:
        return None
    if not isinstance(source_address, str) or not source_address or _has_unsafe_chars(source_address):
        raise ValueError("invalid ping source_address")
    try:
        addr = ipaddress.ip_address(source_address)
    except ValueError:
        raise ValueError("invalid ping source_address") from None
    if getattr(addr, "scope_id", None):
        raise ValueError("invalid ping source_address")
    return source_address


def build_ping_command(
    host: str,
    *,
    count: int = 1,
    timeout_s: float = 2.0,
    interface: str | None = None,
    source_address: str | None = None,
) -> list[str]:
    """Return an OS-appropriate argv for a single ping.

    Semantics of the timeout flag differ across platforms — keep them
    explicit so dev (macOS) and prod (Linux) both produce meaningful RTTs:

    - **Linux** ``ping -W <seconds>`` per-packet reply timeout.
    - **macOS** ``ping -t <seconds>`` total timeout (``-W`` would be ms).
    - **Windows** ``ping -w <milliseconds>`` per-reply timeout.
    """
    host = _validate_ping_host(host)
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100:
        raise ValueError("count must be an integer between 1 and 100")
    if (
        isinstance(timeout_s, bool)
        or not isinstance(timeout_s, (int, float))
        or not _is_finite_number(timeout_s)
        or not 0 < timeout_s <= 300
    ):
        raise ValueError("timeout_s must be a finite number in (0, 300]")
    interface = _validate_ping_interface(interface)
    source_address = _validate_source_address(source_address)
    if source_address is not None:
        try:
            if ipaddress.ip_address(host).version != ipaddress.ip_address(source_address).version:
                source_address = None
        except ValueError:
            pass

    os_name = platform.system()
    timeout_ms = max(1, int(timeout_s * 1000))
    seconds = max(1, int(timeout_s))
    if os_name == "Windows":
        cmd = ["ping", "-n", str(count), "-w", str(timeout_ms)]
        # Windows ping.exe only supports -S source binding for IPv6. For IPv4
        # targets the OS routing table remains authoritative.
        if source_address and ":" in source_address:
            cmd.extend(["-S", source_address])
        cmd.append(host)
        return cmd
    if os_name == "Darwin":
        cmd = ["ping", "-c", str(count), "-t", str(seconds)]
        if source_address:
            cmd.extend(["-S", source_address])
        cmd.append(host)
        return cmd
    cmd = ["ping", "-c", str(count), "-W", str(seconds)]
    if interface:
        cmd.extend(["-I", interface])
    cmd.append(host)
    return cmd


async def do_ping(
    address: str,
    *,
    timeout_s: float = 2.0,
    interface: str | None = None,
    source_address: str | None = None,
) -> dict:
    """Run one ping and return ``{rtt_ms, success, error, ts, host}``."""
    cmd = build_ping_command(
        address,
        count=1,
        timeout_s=timeout_s,
        interface=interface,
        source_address=source_address,
    )
    ts = utcnow_iso()
    proc = None
    spawn = asyncio.create_task(asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_command_env(),
    ))
    try:
        # Keep ownership even when cancellation arrives before spawn returns.
        proc = await asyncio.shield(spawn)
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s + 2.0)
        output = stdout.decode(errors="replace") + stderr.decode(errors="replace")
        parsed = parse_ping_output(output, platform.system())
        if proc.returncode and parsed["success"]:
            parsed = {
                "success": False, "rtt_ms": None, "error": f"ping exited with status {proc.returncode}",
            }
    except (TimeoutError, asyncio.CancelledError) as exc:
        async def reap() -> None:
            try:
                child = proc if proc is not None else await spawn
            except OSError:
                return
            if child.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    child.kill()
                # Drain the pipes while reaping the child.
                with contextlib.suppress(OSError):
                    await child.communicate()
            await child.wait()

        cleanup = asyncio.create_task(reap())
        cancellation = exc if isinstance(exc, asyncio.CancelledError) else None
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError as later:
                cancellation = cancellation or later
        cleanup.result()
        if cancellation is not None:
            raise cancellation
        parsed = {"success": False, "rtt_ms": None, "error": "Process timeout"}
    except FileNotFoundError:
        parsed = {"success": False, "rtt_ms": None, "error": "ping command not found"}
    except Exception as exc:
        parsed = {"success": False, "rtt_ms": None, "error": str(exc)}
    parsed["ts"] = ts
    parsed["host"] = address
    return parsed


def _command_env() -> dict[str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    if platform.system() != "Windows":
        env["PATH"] = env.get("PATH") or "/usr/bin:/bin:/usr/sbin:/sbin"
    return env


class PingScheduler:
    def __init__(
        self,
        store: Store,
        *,
        max_concurrent: int = 64,
        timeout_s: float = 2.0,
        broadcaster: Broadcaster | None = None,
        sample_observer: SampleObserver | None = None,
    ) -> None:
        if isinstance(max_concurrent, bool) or not isinstance(max_concurrent, int) or max_concurrent < 1:
            raise ValueError("max_concurrent must be a positive integer")
        if (
            isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not _is_finite_number(timeout_s)
            or not 0 < timeout_s <= 300
        ):
            raise ValueError("timeout_s must be a finite number in (0, 300]")
        self.store = store
        self.timeout_s = float(timeout_s)
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.broadcaster = broadcaster
        self.sample_observer = sample_observer
        self.check_binding: Callable[[float], Awaitable[None]] | None = None
        self.sample_allowed: Callable[[int], bool] | None = None
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self.ping_interface: str | None = None
        self.ping_source_address: str | None = None
        self._binding_generation = 0
        # Cached per running host_id so reconcile can detect changes that
        # require a task restart (address/interval/interface).
        self._retiring: dict[int, set[asyncio.Task]] = {}
        self._signatures: dict[int, tuple[str, int, float, str | None, str | None]] = {}
        # Outage detection state lives on the scheduler (not in _host_loop)
        # so a task restart (interface/interval change, monitoring stop/start)
        # cannot reset it and emit duplicate outage events. Only a deletion
        # or a new target version starts with fresh state.
        self._outage_state: dict[int, _OutageState] = {}
        self._stop = asyncio.Event()
        # True between start() and stop(). Reconcile no-ops while inactive
        # so CRUD against a paused server doesn't silently start pinging.
        self._started = False

    # ---- public lifecycle ----------------------------------------------------

    async def start(self) -> None:
        """Start a host_loop for every enabled host whose group is enabled."""
        self._started = True
        try:
            disabled_groups = await self.store.disabled_group_names()
            hosts = await self.store.list_hosts()
        except BaseException:
            self._started = False
            raise
        for host in hosts:
            # A concurrent API reconcile may run between `_started = True`
            # and this point (it holds a different lock) and spawn loops
            # already — skip those instead of orphaning their tasks (audit fix).
            if host.id in self._tasks:
                continue
            if host.enabled and host.group_name not in disabled_groups:
                self._spawn(host)

    async def stop(self) -> None:
        self._started = False
        self._stop.set()
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        retiring = [task for group in self._retiring.values() for task in group]
        if tasks or retiring:
            await asyncio.gather(*tasks, *retiring, return_exceptions=True)
        self._retiring.clear()
        self._tasks.clear()
        self._signatures.clear()
        self._stop.clear()

    @property
    def is_started(self) -> bool:
        return self._started

    def set_ping_interface(
        self, interface: str | None, *, source_address: str | None = None
    ) -> None:
        validated_interface = _validate_ping_interface(None if interface == "" else interface)
        validated_source = _validate_source_address(source_address if validated_interface else None)
        binding = (validated_interface, validated_source)
        if binding != (self.ping_interface, self.ping_source_address):
            self.ping_interface, self.ping_source_address = binding
            self._binding_generation += 1

    def reconcile(self, hosts: list[Host], *, disabled_groups: set[str] | None = None) -> None:
        """Sync the running host_loops with the given desired set.

        - Hosts present + enabled with **changed** address/interval: restart task.
        - Hosts present + enabled without changes: leave task running.
        - Hosts disabled or absent: cancel any running task.
        - Hosts in a disabled group: cancel.

        No-ops while the scheduler is not started: CRUD against a paused server
        only updates the DB. The next `start()` will pick up the new state.
        """
        if not self._started:
            return
        dg = disabled_groups or set()
        desired = {h.id: h for h in hosts if h.enabled and h.group_name not in dg}

        # cancel removed/disabled OR changed
        for hid in list(self._tasks):
            current = desired.get(hid)
            signature = self._signatures.get(hid)
            if current is None or self._host_signature(current) != signature:
                task = self._tasks.pop(hid)
                self._signatures.pop(hid, None)
                task.cancel()
                retired = self._retiring.setdefault(hid, set())
                retired.add(task)

                def forget(done: asyncio.Task, host_id: int = hid, group: set = retired) -> None:
                    group.discard(done)
                    if not group and self._retiring.get(host_id) is group:
                        self._retiring.pop(host_id, None)

                task.add_done_callback(forget)

        # spawn new (or replacements for cancelled)
        for h in desired.values():
            if h.id not in self._tasks:
                self._spawn(h)

        # Disabled hosts retain state for the same target version.
        versions = {h.id: h.target_version for h in hosts}
        for hid, state in list(self._outage_state.items()):
            if versions.get(hid) != state.target_version:
                self._outage_state.pop(hid, None)

    # ---- internals -----------------------------------------------------------

    def _host_signature(self, host: Host) -> tuple[str, int, float, str | None, str | None]:
        return (host.address, host.target_version, host.interval_s, self.ping_interface, self.ping_source_address)

    def _spawn(self, host: Host) -> None:
        # Defensive: never overwrite a live task — that would orphan a still
        # running ping loop (duplicate pings for the same host, audit fix).
        existing = self._tasks.get(host.id)
        if existing is not None and not existing.done():
            existing.cancel()
        self._signatures[host.id] = self._host_signature(host)
        async def after_retired() -> None:
            pending = self._retiring.get(host.id, set()).copy()
            if pending:
                await asyncio.shield(asyncio.gather(*pending, return_exceptions=True))
            group = self._retiring.get(host.id)
            if group is not None:
                group.difference_update(pending)
                if not group:
                    self._retiring.pop(host.id, None)
            await self._host_loop(host)

        self._tasks[host.id] = asyncio.create_task(after_retired(), name=f"ping-host-{host.id}")

    async def _host_loop(self, host: Host) -> None:
        # jitter so 254 hosts do not bunch on the same wallclock millisecond
        await asyncio.sleep(random.uniform(0, host.interval_s))
        # Scheduler-level state: survives task restarts (see __init__).
        state = self._outage_state.get(host.id)
        if state is None or state.target_version != host.target_version:
            state = _OutageState(target_version=host.target_version)
            self._outage_state[host.id] = state
        while not self._stop.is_set():
            if self.sample_allowed and not self.sample_allowed(host.id):
                await asyncio.sleep(host.interval_s)
                continue
            attempted = False
            try:
                async with self.semaphore:
                    if self.sample_allowed and not self.sample_allowed(host.id):
                        continue
                    attempted = True
                    interface, source = self.ping_interface, self.ping_source_address
                    binding_generation = self._binding_generation
                    started = time.monotonic()
                    result = await do_ping(
                        host.address,
                        timeout_s=self.timeout_s,
                        interface=interface,
                        source_address=source,
                    )
                if interface and not result["success"] and self.check_binding:
                    await self.check_binding(started)
                if binding_generation != self._binding_generation:
                    # A binding change invalidates this attempt, including packet counts.
                    attempted = False
                    await asyncio.sleep(host.interval_s)
                    continue
                sample = Sample(
                    host_id=host.id,
                    ts=result["ts"],
                    rtt_ms=result["rtt_ms"],
                    success=result["success"],
                    error=result["error"],
                    target_version=host.target_version,
                )
                await self.store.enqueue_sample(sample)
                # Outage detection: emit events on state transitions.
                if result["success"]:
                    if state.in_outage:
                        await self._emit_event(
                            host, result["ts"], "outage_end", "host recovered"
                        )
                        state.in_outage = False
                    state.fail_streak = 0
                else:
                    state.fail_streak += 1
                    if state.fail_streak >= OUTAGE_THRESHOLD_FAILS and not state.in_outage:
                        why = result.get("error") or "no response"
                        await self._emit_event(
                            host,
                            result["ts"],
                            "outage_start",
                            f"failed {OUTAGE_THRESHOLD_FAILS}x: {why}",
                        )
                        state.in_outage = True
                if self.broadcaster is not None:
                    # Don't let a stuck broadcaster pace the ping loop.
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(
                            self.broadcaster(
                                {
                                    "type": "sample",
                                    "host_id": host.id,
                                    "target_version": host.target_version,
                                    "ts": result["ts"],
                                    "rtt_ms": result["rtt_ms"],
                                    "success": result["success"],
                                    "error": result["error"],
                                }
                            ),
                            timeout=0.5,
                        )
            except asyncio.CancelledError:
                attempted = False
                raise
            except Exception:
                # Keep the loop alive, but surface systematic failures
                # (store gone, enqueue errors) instead of hiding them (audit fix).
                log.exception(
                    "host loop iteration failed for host %d (%s)", host.id, host.address
                )
            finally:
                if attempted and self.sample_observer is not None:
                    with contextlib.suppress(Exception):
                        self.sample_observer(host.id)
            await asyncio.sleep(host.interval_s)

    async def _emit_event(self, host: Host, ts: str, evt_type: str, msg: str) -> None:
        await self.store.enqueue_event(
            Event(host_id=host.id, ts=ts, type=evt_type, message=msg, target_version=host.target_version)
        )
        if self.broadcaster is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    self.broadcaster(
                        {"type": "event", "host_id": host.id, "target_version": host.target_version, "ts": ts,
                         "evt_type": evt_type, "message": msg}
                    ),
                    timeout=0.5,
                )
