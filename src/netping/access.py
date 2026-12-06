"""Access boundary shared by HTTP and WebSocket traffic."""

from __future__ import annotations

import hmac
from ipaddress import ip_address
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

Origin = tuple[str, str, int]


def is_loopback(host: str) -> bool:
    if not isinstance(host, str):
        return False
    if host.lower() == "localhost":
        return True
    try:
        address = ip_address(host)
    except ValueError:
        return False
    return address.is_loopback and not getattr(address, "scope_id", None)


def parse_origin(value: str) -> Origin | None:
    if not isinstance(value, str):
        return None
    _, separator, authority = value.partition("://")
    if (
        not separator
        or authority.endswith(":")
        or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in value)
        or any(char in authority for char in "/?#\\%")
    ):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
            return None
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        if not 1 <= port <= 65535:
            return None
    except ValueError:
        return None
    return url.scheme, url.hostname, port


class AccessBoundary:
    """Permit loopback peers or requests authenticated by a trusted proxy."""

    def __init__(
        self, app: ASGIApp, *, proxy_token: str | None, origins: list[str]
    ) -> None:
        self.app = app
        if proxy_token is not None and proxy_token != "":
            if (
                not isinstance(proxy_token, str)
                or not proxy_token.strip()
                or not proxy_token.isascii()
                or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in proxy_token)
            ):
                raise ValueError("invalid proxy_token")
            self.proxy_token = proxy_token.encode("ascii")
        else:
            self.proxy_token = None
        validated_origins: set[Origin] = set()
        public_hosts: set[str] = set()
        for origin in origins:
            parsed = parse_origin(origin)
            if parsed is None:
                raise ValueError(f"invalid origin: {origin!r}")
            validated_origins.add(parsed)
            origin_scheme, host, port = parsed
            host_part = f"[{host}]" if ":" in host else host
            public_hosts.add(f"{host_part}:{port}")
            default_port = 443 if origin_scheme == "https" else 80
            if port == default_port:
                public_hosts.add(host_part)
        self.origins = validated_origins
        self.public_hosts = public_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        if self._allowed(scope):
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await JSONResponse({"detail": "access denied"}, status_code=403)(scope, receive, send)

    def _allowed(self, scope: Scope) -> bool:
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1:
            return False
        scheme = "https" if scope["scheme"] in {"https", "wss"} else "http"
        request_origin = parse_origin(f"{scheme}://{hosts[0]}")
        if request_origin is None:
            return False

        local_host = is_loopback(request_origin[1])
        client = scope.get("client")
        local = local_host and client is not None and is_loopback(client[0])
        if scope["type"] == "http" and scope["path"] == "/healthz":
            return (
                local
                and scope["method"] in {"GET", "HEAD"}
                and self._browser_allowed(headers, request_origin)
            )

        if self.proxy_token is None:
            if not local:
                return False
        else:
            known_host = local_host or hosts[0].lower() in self.public_hosts
            presented = headers.getlist("x-ping-proxy-token")
            if not known_host or len(presented) != 1 or not hmac.compare_digest(
                presented[0].encode("latin-1"), self.proxy_token
            ):
                return False

        return self._browser_allowed(headers, request_origin if local else None)

    def _browser_allowed(self, headers: Headers, request_origin: Origin | None) -> bool:
        browser_origins = headers.getlist("origin")
        if not browser_origins:
            return True
        if len(browser_origins) != 1:
            return False
        origin = parse_origin(browser_origins[0])
        return origin is not None and (origin == request_origin or origin in self.origins)
