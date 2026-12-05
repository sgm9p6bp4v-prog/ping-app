"""Regression tests for transient HTTPException retries in netping.check_ready."""

from __future__ import annotations

import io
import json
from http import HTTPStatus
from http.client import BadStatusLine, IncompleteRead
from pathlib import Path
from types import SimpleNamespace
from urllib.response import addinfourl

import pytest

from netping import check_ready


def _ok_healthz_response(release: str) -> addinfourl:
    body = io.BytesIO(json.dumps({"status": "ok", "release": release}).encode("utf-8"))
    return addinfourl(body, {}, "http://127.0.0.1:8000/healthz", HTTPStatus.OK)


@pytest.mark.parametrize(
    "transient_exc",
    [BadStatusLine("HTTP/1.1"), IncompleteRead(b"partial")],
    ids=["bad-status-line", "incomplete-read"],
)
def test_check_ready_retries_transient_http_exception_until_healthy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    transient_exc: Exception,
) -> None:
    fake_module = tmp_path / "src/netping/check_ready.py"
    fake_module.parent.mkdir(parents=True)
    (tmp_path / "release-id").write_text("rel-w71\n", encoding="utf-8")
    monkeypatch.setattr(check_ready, "__file__", str(fake_module))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")

    attempts = 0

    class FlakyOpener:
        def open(self, url: str, *, timeout: float):  # noqa: ARG002
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise transient_exc
            return _ok_healthz_response("rel-w71")

    ticks = iter([0.0, 0.0, 0.25, 16.0])
    clock = SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None)
    monkeypatch.setattr(check_ready, "time", clock)
    monkeypatch.setattr(check_ready, "build_opener", lambda _: FlakyOpener())

    assert check_ready.main() == 0
    assert attempts == 2


def test_check_ready_happy_path_succeeds_on_first_probe(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake_module = tmp_path / "src/netping/check_ready.py"
    fake_module.parent.mkdir(parents=True)
    (tmp_path / "release-id").write_text("rel-w71\n", encoding="utf-8")
    monkeypatch.setattr(check_ready, "__file__", str(fake_module))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")

    attempts = 0

    class HealthyOpener:
        def open(self, url: str, *, timeout: float):  # noqa: ARG002
            nonlocal attempts
            attempts += 1
            return _ok_healthz_response("rel-w71")

    ticks = iter([0.0, 0.0, 16.0])
    clock = SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None)
    monkeypatch.setattr(check_ready, "time", clock)
    monkeypatch.setattr(check_ready, "build_opener", lambda _: HealthyOpener())

    assert check_ready.main() == 0
    assert attempts == 1
