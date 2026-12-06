"""REST CRUD for hosts + history + meta endpoints.

WebSocket broadcasts of CRUD events are emitted via the ``WebSocketHub`` so
all connected browsers stay in sync (PRD §4.5).
"""

from __future__ import annotations

import asyncio
import ipaddress
import platform
import re
import socket
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from . import __version__, network
from .monitoring import NoMonitoringTargetsError
from .pinger import _SAFE_SCOPE_RE
from .store import Host, HostCapacityError, Store, validate_group_name
from .ws import WebSocketHub

# RFC 1123 hostname (lenient) — labels of 1..63 chars, dots between.
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)"
    r"(\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$"
)

# Hard caps to prevent DoS via unbounded queries.
HISTORY_MAX_LIMIT = 100_000
EVENTS_MAX_LIMIT = 5_000
# Hard cap on total hosts. PRD §1 sizes for one /24 (254 hosts). Anything more
# would push past designed scheduler/SQLite/WS budgets. Final audit GPT.
HOST_CAP = 254


def _normalize_cidr(value: str) -> str:
    """Normalize a CIDR string to its network form (e.g. "10.0.0.5/24" →
    "10.0.0.0/24"). Shared by the CidrIn validator (add path) and the delete
    endpoint so stored and queried forms always match.

    Raises ValueError on invalid input."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise ValueError("CIDR must not contain control characters")
    try:
        return str(ipaddress.ip_network(value.strip(), strict=False))
    except ValueError as e:
        raise ValueError(f"invalid CIDR {value!r}: {e}") from e


def _validate_address(value: str) -> str:
    v = value.strip()
    if not v:
        raise ValueError("address must not be empty")
    try:
        address = ipaddress.ip_address(v)
    except ValueError:
        if _HOSTNAME_RE.fullmatch(v):
            return v
    else:
        if isinstance(address, ipaddress.IPv6Address) and (
            (scope := address.scope_id) and not _SAFE_SCOPE_RE.fullmatch(scope)
        ):
            raise ValueError("IPv6 scope must be a valid interface identifier")
        return v
    raise ValueError(f"address {value!r} is neither a valid IP nor hostname")


def _validate_host_name(value: str) -> str:
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        raise ValueError("host name must not contain control characters")
    stripped = value.strip()
    if not stripped:
        raise ValueError("host name must not be empty")
    return stripped


class HostIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=253)
    group_name: str = Field(default="default", min_length=1, max_length=80)
    interval_s: float = Field(default=1.0, ge=0.2, le=60.0)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _validate_host_name(v)

    @field_validator("address")
    @classmethod
    def _addr(cls, v: str) -> str:
        return _validate_address(v)

    @field_validator("group_name")
    @classmethod
    def _group(cls, value: str) -> str:
        return validate_group_name(value)


class HostPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, min_length=1, max_length=253)
    group_name: str | None = Field(default=None, min_length=1, max_length=80)
    interval_s: float | None = Field(default=None, ge=0.2, le=60.0)
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _validate_host_name(v)

    @field_validator("address")
    @classmethod
    def _addr(cls, v: str | None) -> str | None:
        return None if v is None else _validate_address(v)

    @field_validator("group_name")
    @classmethod
    def _group(cls, value: str | None) -> str | None:
        return None if value is None else validate_group_name(value)


class MonitoringStartIn(BaseModel):
    packet_limit: int | None = Field(default=None, ge=1, le=1000)


MONITORING_START_BODY = Body()


class NetworkInterfacePatch(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
            raise ValueError("network interface name must not contain control characters")
        stripped = value.strip()
        if not stripped or stripped.startswith("-"):
            raise ValueError("network interface name must not be empty or start with '-'")
        return stripped


def _store(request: Request) -> Store:
    return request.app.state.store


def _hub(request: Request) -> WebSocketHub:
    return request.app.state.hub


def _detect_lan_ip() -> str:
    """UDP-probe trick to find the routable LAN IP without sending traffic."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
    except OSError:
        return "unavailable"


router = APIRouter()


def _monitoring(request: Request):
    return request.app.state.monitoring


@router.get("/api/monitoring")
async def monitoring_status(request: Request) -> dict[str, Any]:
    return _monitoring(request).status()


@router.post("/api/monitoring/start")
async def monitoring_start(
    request: Request,
    payload: Annotated[MonitoringStartIn | None, MONITORING_START_BODY] = None,
) -> dict[str, Any]:
    try:
        if payload is None:
            return await _monitoring(request).start()
        return await _monitoring(request).start(packet_limit=payload.packet_limit)
    except NoMonitoringTargetsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/monitoring/stop")
async def monitoring_stop(request: Request) -> dict[str, Any]:
    return await _monitoring(request).stop()


@router.get("/api/info")
async def info(request: Request) -> dict[str, Any]:
    selected_interface = await _store(request).get_setting("ping_interface", "auto")
    return {
        "version": __version__,
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "hostname": socket.gethostname(),
        "lan_ip": _detect_lan_ip(),
        "os": platform.system(),
        "ws_clients": len(_hub(request)),
        "ping_interface": await network.interface_snapshot_async(selected_interface),
    }


# Backward-compat: keep /info for now, alias to /api/info.
@router.get("/info", include_in_schema=False)
async def info_alias(request: Request) -> dict[str, Any]:
    return await info(request)


@router.get("/api/hosts")
async def list_hosts(request: Request) -> list[dict[str, Any]]:
    hosts = await _store(request).list_hosts()
    return [h.to_dict() for h in hosts]


@router.get("/api/network/interfaces")
async def network_interfaces(request: Request) -> dict[str, Any]:
    return await refresh_network(request.app)


@router.patch("/api/network/interface")
async def patch_network_interface(
    payload: NetworkInterfacePatch, request: Request
) -> dict[str, Any]:
    snapshot = await refresh_network(request.app, selection=payload.name)
    await _reconcile(request)
    return snapshot


async def refresh_network(
    app: Any, *, selection: str | None = None, checked_after: float | None = None
) -> dict[str, Any]:
    state = app.state
    # A standalone router (without the production lifespan) still supports reads.
    if not hasattr(state, "network_lock"):
        state.network_lock = asyncio.Lock()
        state.network_checked_at = 0.0
        state.network_snapshot = None
    async with state.network_lock:
        # Concurrent failed attempts share one check taken after they started.
        if checked_after is not None and state.network_checked_at >= checked_after:
            return state.network_snapshot
        store = state.store
        configured = (
            network.normalize_interface_selection(selection)
            if selection is not None else await store.get_setting("ping_interface", "auto")
        )
        checked_at = time.monotonic()
        snapshot = await network.interface_snapshot_async(configured)
        if selection is not None:
            if snapshot["fallback"]:
                raise HTTPException(status_code=422, detail="network interface not available")
            await store.set_setting("ping_interface", configured)
        binding = snapshot["binding"]
        scheduler = getattr(state, "scheduler", None)
        if scheduler is not None:
            scheduler.set_ping_interface(binding["interface"], source_address=binding["source_address"])
        previous = state.network_snapshot
        state.network_snapshot = snapshot
        state.network_checked_at = checked_at
        if previous is not None and previous != snapshot:
            await state.hub.broadcast({"type": "network_interface", "snapshot": snapshot})
        return snapshot


@router.post("/api/hosts", status_code=status.HTTP_201_CREATED)
async def create_host(payload: HostIn, request: Request) -> dict[str, Any]:
    try:
        h = await _store(request).create_host(max_hosts=HOST_CAP, **payload.model_dump())
    except HostCapacityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await _broadcast_host_event(request, "host_created", h)
    await _reconcile(request)
    return h.to_dict()


@router.get("/api/hosts/{host_id}")
async def get_host(host_id: int, request: Request) -> dict[str, Any]:
    h = await _store(request).get_host(host_id)
    if h is None:
        raise HTTPException(status_code=404, detail="host not found")
    return h.to_dict()


@router.patch("/api/hosts/{host_id}")
async def patch_host(host_id: int, payload: HostPatch, request: Request) -> dict[str, Any]:
    fields = {k: v for k, v in payload.model_dump().items() if v is not None}
    h = await _store(request).update_host(host_id, **fields)
    if h is None:
        raise HTTPException(status_code=404, detail="host not found")
    await _broadcast_host_event(request, "host_updated", h)
    await _reconcile(request)
    return h.to_dict()


@router.delete("/api/hosts/{host_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_host(host_id: int, request: Request) -> None:
    ok = await _store(request).delete_host(host_id)
    if not ok:
        raise HTTPException(status_code=404, detail="host not found")
    await _hub(request).broadcast({"type": "host_deleted", "host_id": host_id})
    await _reconcile(request)


@router.get("/api/hosts/{host_id}/history")
async def history(
    host_id: int,
    request: Request,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=10_000, ge=1, le=HISTORY_MAX_LIMIT),
    target_version: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, Any]:
    if since is not None and until is not None:
        since_cmp = since if since.tzinfo is not None else since.replace(tzinfo=UTC)
        until_cmp = until if until.tzinfo is not None else until.replace(tzinfo=UTC)
        if until_cmp < since_cmp:
            raise HTTPException(status_code=422, detail="until must not be earlier than since")
    store = _store(request)
    host = await store.get_host(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="host not found")
    version = host.target_version if target_version is None else target_version
    address = host.address
    if version != host.target_version:
        target = next((row for row in await store.targets(host_id) if row["version"] == version), None)
        if target is None:
            raise HTTPException(status_code=404, detail="target version not found")
        address = target["address"]
    rows = await store.history(host_id, since=since, until=until, limit=limit, target_version=version)
    return {"host_id": host_id, "target_version": version, "target_address": address,
            "samples": rows, "count": len(rows)}


@router.get("/api/hosts/{host_id}/targets")
async def host_targets(host_id: int, request: Request) -> list[dict[str, Any]]:
    store = _store(request)
    if await store.get_host(host_id) is None:
        raise HTTPException(status_code=404, detail="host not found")
    return await store.targets(host_id)


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    enabled: bool | None = None
    collapsed: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else validate_group_name(value)


class CidrIn(BaseModel):
    cidr: str = Field(min_length=1, max_length=64)

    @field_validator("cidr")
    @classmethod
    def _validate(cls, v: str) -> str:
        return _normalize_cidr(v)


class SuggestionAction(BaseModel):
    host_id: int = Field(ge=1)
    group_name: str = Field(min_length=1, max_length=80)

    @field_validator("group_name")
    @classmethod
    def _group(cls, value: str) -> str:
        return validate_group_name(value)


async def _compute_suggestions(store: Store) -> list[dict[str, Any]]:
    """For each host whose IP falls in some other group's CIDR, surface a
    move-suggestion unless the operator has dismissed it.

    Hostname addresses (non-IP) are skipped — we don't resolve at runtime.
    """
    hosts = await store.list_hosts()
    cidrs_per_group = await store.all_group_cidrs()
    dismissed = await store.list_dismissed()
    if not cidrs_per_group:
        return []
    # Pre-parse CIDR networks, skipping malformed stored entries.
    nets_per_group: dict[str, list[ipaddress.IPv4Network | ipaddress.IPv6Network]] = {}
    for g, cs in cidrs_per_group.items():
        parsed_nets = []
        for c in cs:
            try:
                parsed_nets.append(ipaddress.ip_network(c, strict=False))
            except ValueError:
                continue
        if parsed_nets:
            nets_per_group[g] = parsed_nets
    out: list[dict[str, Any]] = []
    for h in hosts:
        try:
            ip = ipaddress.ip_address(h.address)
        except ValueError:
            continue  # hostname → skip
        for group_name, nets in nets_per_group.items():
            if group_name == h.group_name:
                continue
            if (h.id, group_name) in dismissed:
                continue
            if any(ip in n for n in nets):
                out.append({
                    "host": h.to_dict(),
                    "suggested_group": group_name,
                })
                break  # one suggestion per host is enough
    return out


@router.get("/api/groups")
async def list_groups(request: Request) -> list[dict[str, Any]]:
    return [g.to_dict() for g in await _store(request).list_groups()]


@router.patch("/api/groups")
@router.patch("/api/groups/{name}")
async def patch_group(name: str, payload: GroupPatch, request: Request) -> dict[str, Any]:
    fields = {k: v for k, v in payload.model_dump().items() if v is not None}
    new_name = fields.pop("name", None)
    g = None
    if new_name is not None:
        try:
            g = await _store(request).rename_group(name, new_name)
        except ValueError as exc:
            code = 409 if "exists" in str(exc) else 422
            raise HTTPException(status_code=code, detail=str(exc)) from exc
        if g is None:
            raise HTTPException(status_code=404, detail="group not found")
        if g.name != name:
            await _hub(request).broadcast({
                "type": "group_renamed", "old_name": name, "group": g.to_dict(),
            })
            await _reconcile(request)
            name = g.name
    if fields:
        try:
            g = await _store(request).update_group(name, **fields)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    elif new_name is None:
        g = await _store(request).update_group(name)
    if g is None:
        raise HTTPException(status_code=404, detail="group not found")
    await _hub(request).broadcast({"type": "group_updated", "group": g.to_dict()})
    # If `enabled` flipped, scheduler must reconcile to start/stop the loops.
    if "enabled" in fields:
        await _reconcile(request)
    return g.to_dict()


@router.delete("/api/groups", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/api/groups/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(name: str, request: Request) -> None:
    host_ids = await _store(request).delete_group(name)
    if host_ids is None:
        raise HTTPException(status_code=404, detail="group not found")
    await _hub(request).broadcast({"type": "group_deleted", "name": name})
    for host_id in host_ids:
        await _hub(request).broadcast({"type": "host_deleted", "host_id": host_id})
    await _reconcile(request)


@router.get("/api/group-cidrs")
@router.get("/api/groups/{name}/cidrs")
async def list_group_cidrs(name: str, request: Request) -> list[str]:
    return await _store(request).list_group_cidrs(name)


@router.post("/api/group-cidrs", status_code=status.HTTP_201_CREATED)
@router.post("/api/groups/{name}/cidrs", status_code=status.HTTP_201_CREATED)
async def add_group_cidr(name: str, payload: CidrIn, request: Request) -> dict[str, Any]:
    try:
        await _store(request).add_group_cidr(name, payload.cidr)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await _hub(request).broadcast({
        "type": "group_cidrs_changed", "group_name": name,
        "cidrs": await _store(request).list_group_cidrs(name),
    })
    return {"group_name": name, "cidr": payload.cidr}


@router.delete("/api/group-cidrs", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/api/groups/{name}/cidrs", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group_cidr(
    name: str, request: Request, cidr: str = Query(min_length=1, max_length=64)
) -> None:
    # add stores the normalized form (CidrIn validator) — normalize the query
    # param the same way so e.g. "10.0.0.5/24" matches "10.0.0.0/24" (audit fix).
    try:
        cidr = _normalize_cidr(cidr)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    ok = await _store(request).delete_group_cidr(name, cidr)
    if not ok:
        raise HTTPException(status_code=404, detail="cidr not in group")
    await _hub(request).broadcast({
        "type": "group_cidrs_changed", "group_name": name,
        "cidrs": await _store(request).list_group_cidrs(name),
    })


@router.get("/api/suggestions")
async def list_suggestions(request: Request) -> list[dict[str, Any]]:
    return await _compute_suggestions(_store(request))


@router.post("/api/suggestions/accept")
async def accept_suggestion(payload: SuggestionAction, request: Request) -> dict[str, Any]:
    store = _store(request)
    host = await store.get_host(payload.host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="host not found")
    if await store.get_group(payload.group_name) is None:
        raise HTTPException(status_code=404, detail="group not found")
    updated = await store.update_host(payload.host_id, group_name=payload.group_name)
    if updated is None:
        # Host deleted between the existence check above and the update —
        # report 404 instead of crashing with an AssertionError (audit fix).
        raise HTTPException(status_code=404, detail="host not found")
    await _hub(request).broadcast({"type": "host_updated", "host": updated.to_dict()})
    await _reconcile(request)
    return updated.to_dict()


@router.post("/api/suggestions/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_suggestion(payload: SuggestionAction, request: Request) -> None:
    store = _store(request)
    # Validate referents first: inserting an unknown host/group would hit the
    # FK constraint and surface as a 500 instead of a 404 (audit fix).
    if await store.get_host(payload.host_id) is None:
        raise HTTPException(status_code=404, detail="host not found")
    if await store.get_group(payload.group_name) is None:
        raise HTTPException(status_code=404, detail="group not found")
    await store.dismiss_suggestion(payload.host_id, payload.group_name)


@router.get("/api/events")
async def events(
    request: Request,
    host_id: Annotated[int | None, Query(ge=1)] = None,
    limit: int = Query(default=200, ge=1, le=EVENTS_MAX_LIMIT),
    target_version: Annotated[int | None, Query(ge=1)] = None,
) -> list[dict[str, Any]]:
    if target_version is not None and host_id is None:
        raise HTTPException(status_code=422, detail="target_version requires host_id")
    return await _store(request).events(host_id, limit=limit, target_version=target_version)


# ---- helpers ---------------------------------------------------------------


async def _broadcast_host_event(request: Request, evt_type: str, host: Host) -> None:
    await _hub(request).broadcast({"type": evt_type, "host": host.to_dict()})


async def _reconcile(request: Request) -> None:
    """Synchronous in-handler reconcile.

    Synchronous because parallel reconciles caused state races (Grumpy audit
    Sprint 2). The lock is created in :func:`netping.app.lifespan` to avoid
    a race when two concurrent first-requests would each lazy-init their own
    lock (Final audit A1).
    """
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        return
    lock: asyncio.Lock = request.app.state.reconcile_lock
    async with lock:
        store = _store(request)
        hosts = await store.list_hosts()
        disabled = await store.disabled_group_names()
        scheduler.reconcile(hosts, disabled_groups=disabled)
        monitoring = getattr(request.app.state, "monitoring", None)
        if monitoring is not None:
            await monitoring.reconcile_packet_targets(hosts, disabled_groups=disabled)
