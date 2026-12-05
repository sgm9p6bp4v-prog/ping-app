"""Hardening tests for netping.check_ready host, port, and release-id validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from netping import check_ready


@pytest.mark.parametrize("bad_host", [None, 123])
def test_readiness_host_rejects_non_string_input(bad_host) -> None:
    with pytest.raises(ValueError, match="explicit non-loopback"):
        check_ready.readiness_host(bad_host)


@pytest.mark.parametrize("bad_port", ["abc", "", "0", "-1", "65536"])
def test_main_rejects_invalid_ping_port(
    bad_port: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_module = tmp_path / "src/netping/check_ready.py"
    fake_module.parent.mkdir(parents=True)
    (tmp_path / "release-id").write_text("v1.0.0\n", encoding="utf-8")
    monkeypatch.setattr(check_ready, "__file__", str(fake_module))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", bad_port)
    monkeypatch.setattr(
        check_ready,
        "build_opener",
        lambda *_: (_ for _ in ()).throw(AssertionError("must not probe with invalid port")),
    )

    rc = check_ready.main()

    assert rc == 1
    assert "PING_PORT" in capsys.readouterr().err


@pytest.mark.parametrize("bad_port", ["abc", "0", "65536"])
def test_main_check_bind_rejects_invalid_ping_port(
    bad_port: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", bad_port)

    rc = check_ready.main(check_bind=True)

    assert rc == 1
    assert "PING_PORT" in capsys.readouterr().err


def test_main_rejects_missing_release_id_without_crashing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_module = tmp_path / "src/netping/check_ready.py"
    fake_module.parent.mkdir(parents=True)
    monkeypatch.setattr(check_ready, "__file__", str(fake_module))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")
    monkeypatch.setattr(
        check_ready,
        "build_opener",
        lambda *_: (_ for _ in ()).throw(AssertionError("must not probe without release-id")),
    )

    rc = check_ready.main()

    assert rc == 1
    assert "release-id" in capsys.readouterr().err


def test_main_rejects_empty_release_id_before_probing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_module = tmp_path / "src/netping/check_ready.py"
    fake_module.parent.mkdir(parents=True)
    (tmp_path / "release-id").write_text("   \n", encoding="utf-8")
    monkeypatch.setattr(check_ready, "__file__", str(fake_module))
    monkeypatch.setenv("PING_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("PING_PORT", "8000")
    monkeypatch.setattr(
        check_ready,
        "build_opener",
        lambda *_: (_ for _ in ()).throw(AssertionError("must not probe with empty release-id")),
    )

    rc = check_ready.main()

    assert rc == 1
    assert "release-id" in capsys.readouterr().err
