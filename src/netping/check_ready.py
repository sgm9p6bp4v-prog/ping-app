"""Loopback readiness check for systemd ExecStartPost."""

from __future__ import annotations

import json
import os
import sys
import time
from http import HTTPStatus
from http.client import HTTPException
from ipaddress import ip_address
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

UNSUPPORTED_BIND = (
    "explicit non-loopback listener is unsupported. "
    "Set PING_BIND_HOST to loopback or use a wildcard with the authenticated proxy."
)


def readiness_host(bind_host: str) -> str:
    """Map supported listener addresses to the local HTTP authority."""
    if not isinstance(bind_host, str):
        raise ValueError(UNSUPPORTED_BIND)
    if bind_host.lower() == "localhost":
        return "localhost"
    try:
        address = ip_address(bind_host)
    except ValueError:
        raise ValueError(UNSUPPORTED_BIND) from None
    if getattr(address, "scope_id", None):
        raise ValueError(UNSUPPORTED_BIND)
    if address.is_unspecified:
        return "127.0.0.1" if address.version == 4 else "[::1]"
    if not address.is_loopback:
        raise ValueError(UNSUPPORTED_BIND)
    return str(address) if address.version == 4 else f"[{address}]"


def readiness_port(raw_port: str) -> int:
    """Parse and validate PING_PORT in the TCP port range 1..65535."""
    if (
        not isinstance(raw_port, str)
        or not raw_port.isascii()
        or not raw_port.isdigit()
    ):
        raise ValueError("PING_PORT must be an integer between 1 and 65535")
    normalized_port = raw_port.lstrip("0") or "0"
    if len(normalized_port) > 5:
        raise ValueError("PING_PORT must be an integer between 1 and 65535")
    port = int(normalized_port)
    if not 1 <= port <= 65535:
        raise ValueError("PING_PORT must be an integer between 1 and 65535")
    return port


def main(*, check_bind: bool = False) -> int:
    try:
        probe_host = readiness_host(os.environ.get("PING_BIND_HOST", "127.0.0.1"))
        port = readiness_port(os.environ.get("PING_PORT", "8000"))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    if check_bind:
        return 0
    release_path = Path(__file__).resolve().parents[2] / "release-id"
    try:
        release = release_path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        print(f"unable to read release-id: {exc}", file=sys.stderr)
        return 1
    if not release:
        print("release-id is empty", file=sys.stderr)
        return 1
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with opener.open(f"http://{probe_host}:{port}/healthz", timeout=1) as response:
                if response.status == HTTPStatus.OK:
                    details = json.load(response)
                    if (
                        isinstance(details, dict)
                        and details.get("status") == "ok"
                        and details.get("release") == release
                    ):
                        return 0
        except (URLError, HTTPException, OSError, ValueError):
            pass
        time.sleep(0.25)
    return 1


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--check-bind"]):
        raise SystemExit(2)
    raise SystemExit(main(check_bind=bool(sys.argv[1:])))
