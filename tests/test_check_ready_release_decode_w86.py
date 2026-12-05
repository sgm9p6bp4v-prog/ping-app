"""Regression tests for non-UTF-8 release-id handling in netping.check_ready."""

from __future__ import annotations

import io
import json
from http import HTTPStatus
from pathlib import Path

import pytest

from netping import check_ready


def _fake_module_file(tmp_path: Path) -> Path:
    module_file = tmp_path / "src" / "netping" / "check_ready.py"
    module_file.parent.mkdir(parents=True, exist_ok=True)
    module_file.write_text("", encoding="utf-8")
    return module_file


def test_main_handles_non_utf8_release_id_without_crashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module_file = _fake_module_file(tmp_path)
    (tmp_path / "release-id").write_bytes(b"\xff\xfe\x80invalid-utf8\n")
    monkeypatch.setattr(check_ready, "__file__", str(module_file))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")

    rc = check_ready.main()

    assert rc == 1
    assert "unable to read release-id:" in capsys.readouterr().err


def test_main_reads_valid_utf8_release_id_and_returns_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module_file = _fake_module_file(tmp_path)
    (tmp_path / "release-id").write_text("rel-2026-w86\n", encoding="utf-8")
    monkeypatch.setattr(check_ready, "__file__", str(module_file))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")

    class _FakeResponse(io.BytesIO):
        status = HTTPStatus.OK

        def __enter__(self) -> _FakeResponse:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    class _FakeOpener:
        def open(self, url: str, timeout: float = 1) -> _FakeResponse:
            payload = json.dumps({"status": "ok", "release": "rel-2026-w86"}).encode("utf-8")
            return _FakeResponse(payload)

    monkeypatch.setattr(check_ready, "build_opener", lambda *a, **kw: _FakeOpener())

    assert check_ready.main() == 0
