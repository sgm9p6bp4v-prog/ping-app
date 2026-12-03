"""The supported bind addresses agree with the loopback-only readiness boundary."""

import io
import json
from http import HTTPStatus
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.response import addinfourl

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from netping import app, check_ready
from netping.config import Settings, reset_settings


@pytest.mark.parametrize("host", ["192.0.2.10", "2001:db8::10", "lan.invalid"])
def test_proxy_settings_reject_dedicated_non_loopback_addresses(host):
    with pytest.raises(ValidationError, match="explicit non-loopback"):
        Settings(bind_host=host, proxy_token="fixture-" * 5, cors_origins=["https://proxy.invalid"])


@pytest.mark.parametrize(("bind", "loopback", "status", "expected"), [
    ("127.0.0.1", "127.0.0.1", HTTPStatus.OK, 0),
    ("0.0.0.0", "127.0.0.1", HTTPStatus.OK, 0),
    ("::", "::1", HTTPStatus.OK, 0),
    ("0:0:0:0:0:0:0:1", "::1", HTTPStatus.OK, 0),
    pytest.param("127.0.0.1", "127.0.0.1", HTTPStatus.ACCEPTED, 1, id="http-202"),
])
def test_probe_requires_http_200_and_matching_release(
    bind, loopback, status, expected, monkeypatch, tmp_path,
):
    monkeypatch.setenv("PING_DB_PATH", str(tmp_path / "test.sqlite"))
    monkeypatch.setenv("PING_BIND_HOST", bind)
    monkeypatch.setenv("PING_PROXY_TOKEN", "fixture-" * 5)
    monkeypatch.setenv("PING_CORS_ORIGINS", '["https://proxy.invalid"]')
    reset_settings()
    try:
        for module in (app, check_ready):
            path = tmp_path / "src/netping" / f"{module.__name__}.py"
            monkeypatch.setattr(module, "__file__", str(path))
        (tmp_path / "src/netping").mkdir(parents=True)
        (tmp_path / "release-id").write_text("fixture-release\n")
        product = app.create_app()
        product.state.store = SimpleNamespace(writer_healthy=lambda: True, writer_status=dict)
        calls = []
        authority = f"[{loopback}]" if ":" in loopback else loopback

        class Transport:
            def open(self, url, *, timeout):
                assert url == f"http://{authority}:8000/healthz"
                response = TestClient(product, client=(loopback, 49000)).get(
                    "/healthz", headers={"Host": f"{authority}:8000"},
                )
                calls.append(response.status_code)
                if response.status_code != 200:
                    raise HTTPError(url, response.status_code, "fixture", {}, None)
                body = io.BytesIO(json.dumps(response.json()).encode())
                return addinfourl(body, response.headers, url, status)

        ticks = iter([0, 0, 16])
        clock = SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None)
        monkeypatch.setattr(check_ready, "time", clock)
        monkeypatch.setattr(check_ready, "build_opener", lambda _: Transport())
        assert check_ready.main() == expected
        assert calls == [200]
        remote = TestClient(product, client=("192.0.2.20", 49000))
        assert remote.get("/healthz", headers={"Host": f"{authority}:8000"}).status_code == 403
    finally:
        reset_settings()
