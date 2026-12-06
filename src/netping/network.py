"""Network-interface discovery and ping binding helpers."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import socket
import subprocess
from dataclasses import dataclass
from ipaddress import IPv4Address
from typing import Any

AUTO_INTERFACE = "auto"
_UNIX_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


@dataclass(slots=True)
class NetworkInterface:
    name: str
    addresses: list[str]
    is_default: bool = False
    is_loopback: bool = False

    def to_dict(self) -> dict[str, Any]:
        label = self.name
        if self.addresses:
            label = f"{label} · {self.addresses[0]}"
        return {
            "name": self.name,
            "label": label,
            "addresses": self.addresses,
            "is_default": self.is_default,
            "is_loopback": self.is_loopback,
        }


def interface_snapshot(selected_name: str | None = None) -> dict[str, Any]:
    """Return UI-ready network interface state.

    ``selected='auto'`` means the ping command does not bind explicitly and the
    OS routing table decides. ``active`` still reports the current default
    interface so the hero can show what the server is likely using.
    """
    configured = normalize_interface_selection(selected_name)
    interfaces = list_network_interfaces()
    by_name = {iface.name: iface for iface in interfaces}
    default_iface = next((iface for iface in interfaces if iface.is_default), None)
    default_name = default_iface.name if default_iface else None
    selected = configured if configured in by_name else AUTO_INTERFACE

    active_name = default_name if selected == AUTO_INTERFACE else selected
    active_iface = by_name.get(active_name) if active_name else None

    auto_label = "auto"
    if default_name:
        auto_label = f"auto · {default_name}"
        if default_iface.addresses:
            auto_label = f"{auto_label} · {default_iface.addresses[0]}"

    return {
        "configured": configured,
        "selected": selected,
        "fallback": configured != selected,
        "active": active_iface.to_dict() if active_iface else None,
        "binding": {
            "interface": None if selected == AUTO_INTERFACE else selected,
            "source_address": _binding_address(by_name[selected].addresses) if selected != AUTO_INTERFACE else None,
        },
        "interfaces": [
            {
                "name": AUTO_INTERFACE,
                "label": auto_label,
                "addresses": default_iface.addresses if default_iface else [],
                "is_default": True,
                "is_loopback": False,
            },
            *[iface.to_dict() for iface in interfaces],
        ],
    }


# ---- async facade -----------------------------------------------------------
# The helpers in this module shell out synchronously (subprocess.run, up to
# ~0.8s per command). Async callers (FastAPI handlers, lifespan) must use these
# wrappers so the blocking work runs off the event loop. The sync functions
# stay public for tests and internal callers. Each wrapper resolves the sync
# function as a module global at call time, so monkeypatching e.g.
# ``netping.network.list_network_interfaces`` still intercepts.


async def interface_snapshot_async(selected_name: str | None = None) -> dict[str, Any]:
    return await asyncio.to_thread(interface_snapshot, selected_name)


async def list_network_interfaces_async() -> list[NetworkInterface]:
    return await asyncio.to_thread(list_network_interfaces)


async def ping_binding_for_selection_async(
    selected_name: str | None,
) -> tuple[str | None, str | None]:
    return await asyncio.to_thread(ping_binding_for_selection, selected_name)


def normalize_interface_selection(name: str | None) -> str:
    if not isinstance(name, str):
        return AUTO_INTERFACE
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return AUTO_INTERFACE
    selected = name.strip()
    if not selected or selected.startswith("-"):
        return AUTO_INTERFACE
    return selected


def ping_binding_for_selection(selected_name: str | None) -> tuple[str | None, str | None]:
    """Return ``(interface_name, source_address)`` for the ping scheduler."""
    binding = interface_snapshot(selected_name)["binding"]
    return binding["interface"], binding["source_address"]


def list_network_interfaces() -> list[NetworkInterface]:
    default_name = detect_default_interface()
    address_map = _interface_address_map()
    names = _interface_names(address_map)
    interfaces: list[NetworkInterface] = []
    for name in names:
        addresses = address_map.get(name, [])
        if not addresses and name != default_name and not _is_loopback(name):
            continue
        interfaces.append(
            NetworkInterface(
                name=name,
                addresses=addresses,
                is_default=name == default_name,
                is_loopback=_is_loopback(name),
            )
        )
    interfaces.sort(key=lambda item: (not item.is_default, item.is_loopback, item.name))
    return interfaces


def detect_default_interface() -> str | None:
    os_name = platform.system()
    if os_name == "Darwin":
        out = _run(["route", "-n", "get", "default"])
        match = re.search(r"^\s*interface:\s*(\S+)", out, re.MULTILINE)
        return match.group(1) if match else None
    if os_name == "Linux":
        out = _run(["ip", "route", "get", "1.1.1.1"])
        match = re.search(r"\bdev\s+(\S+)", out)
        if match:
            return match.group(1)
        out = _run(["ip", "route", "show", "default"])
        match = re.search(r"\bdev\s+(\S+)", out)
        return match.group(1) if match else None
    if os_name == "Windows":
        for item in _windows_ip_configuration():
            raw_name = item.get("InterfaceAlias")
            name = raw_name.strip() if isinstance(raw_name, str) else ""
            gateways = _coerce_str_list(item.get("DefaultGateway"))
            if name and gateways:
                return name
    return None


def source_address_for_interface(name: str | None) -> str | None:
    selected = normalize_interface_selection(name)
    if selected == AUTO_INTERFACE:
        return None
    return _binding_address(_interface_address_map().get(selected, []))


def _valid_ipv4(raw: str) -> str | None:
    try:
        return str(IPv4Address(raw))
    except ValueError:
        return None


def _binding_address(addresses: list[str]) -> str | None:
    valid: list[IPv4Address] = []
    for raw in addresses:
        try:
            addr = IPv4Address(raw)
        except ValueError:
            continue
        if addr.is_unspecified:
            continue
        valid.append(addr)
        if not addr.is_loopback and not addr.is_link_local:
            return str(addr)
    return str(valid[0]) if valid else None


def _interface_names(address_map: dict[str, list[str]]) -> list[str]:
    if platform.system() == "Windows":
        return list(address_map)
    names: list[str] = []
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        names = []
    for name in address_map:
        if name not in names:
            names.append(name)
    return names


def _interface_address_map() -> dict[str, list[str]]:
    os_name = platform.system()
    if os_name == "Linux":
        mapped = _linux_address_map()
        if mapped:
            return mapped
    if os_name == "Darwin":
        return _darwin_address_map()
    if os_name == "Windows":
        return _windows_address_map()
    return _ifconfig_address_map()


def _linux_address_map() -> dict[str, list[str]]:
    out = _run(["ip", "-o", "-4", "addr", "show"])
    mapped: dict[str, list[str]] = {}
    for line in out.splitlines():
        match = re.search(r"^\d+:\s+([^:\s]+).*?\binet\s+([0-9.]+)(?:/|\s|$)", line)
        if not match:
            continue
        address = _valid_ipv4(match.group(2))
        if not address:
            continue
        name = match.group(1).split("@", 1)[0]
        bucket = mapped.setdefault(name, [])
        if address not in bucket:
            bucket.append(address)
    return mapped


def _darwin_address_map() -> dict[str, list[str]]:
    mapped: dict[str, list[str]] = {}
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        names = []
    for name in names:
        if not name or name.startswith("-"):
            continue
        out = _run(["ipconfig", "getifaddr", name])
        address = _valid_ipv4(out.strip())
        if address:
            bucket = mapped.setdefault(name, [])
            if address not in bucket:
                bucket.append(address)
    fallback = _ifconfig_address_map()
    for name, addresses in fallback.items():
        for address in addresses:
            if address not in mapped.setdefault(name, []):
                mapped[name].append(address)
    return mapped


def _windows_address_map() -> dict[str, list[str]]:
    mapped: dict[str, list[str]] = {}
    for item in _windows_ip_configuration():
        raw_name = item.get("InterfaceAlias")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        addresses = [
            addr
            for raw in _coerce_str_list(item.get("IPv4Address"))
            if (addr := _valid_ipv4(raw)) is not None
        ]
        if name and addresses:
            bucket = mapped.setdefault(name, [])
            for addr in addresses:
                if addr not in bucket:
                    bucket.append(addr)
    return mapped


def _windows_ip_configuration() -> list[dict[str, Any]]:
    script = (
        "Get-NetIPConfiguration | "
        "Select-Object InterfaceAlias,InterfaceIndex,"
        "@{Name='IPv4Address';Expression={$_.IPv4Address.IPAddress}},"
        "@{Name='DefaultGateway';Expression={$_.IPv4DefaultGateway.NextHop}},"
        "@{Name='NetAdapterStatus';Expression={$_.NetAdapter.Status}} | "
        "ConvertTo-Json -Compress -Depth 4"
    )
    out = _run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ]
    ).strip()
    if not out:
        return []
    try:
        parsed = json.loads(out)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    return []


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = [item for item in value if isinstance(item, str)]
    else:
        values = []
    return [item.strip() for item in values if item.strip()]


def _ifconfig_address_map() -> dict[str, list[str]]:
    out = _run(["ifconfig"])
    mapped: dict[str, list[str]] = {}
    current: str | None = None
    for line in out.splitlines():
        header = re.match(r"^([A-Za-z0-9_.:+-]+?):?\s", line)
        if header:
            name = header.group(1)
            mapped.setdefault(name, [])
            current = name
            continue
        if current is None:
            continue
        match = re.search(r"\binet\s+(?:addr:)?([0-9.]+)", line)
        if match and not match.group(1).startswith("255."):
            address = _valid_ipv4(match.group(1))
            if address and address not in mapped[current]:
                mapped[current].append(address)
    return {name: addresses for name, addresses in mapped.items() if addresses}


def _is_loopback(name: str) -> bool:
    return name.startswith(("lo", "Loopback"))


def _run(cmd: list[str]) -> str:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            check=False,
            env=_command_env(),
            text=True,
            errors="replace",
            timeout=0.8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout


def _command_env() -> dict[str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    if platform.system() != "Windows":
        env["PATH"] = env.get("PATH") or _UNIX_PATH
    return env
