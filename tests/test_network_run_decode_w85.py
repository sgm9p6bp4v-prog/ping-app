"""Regression tests for non-UTF-8 subprocess output in netping.network._run."""

from __future__ import annotations

import sys

from netping import network


def test_run_replaces_invalid_utf8_bytes_without_crashing() -> None:
    cmd = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write(b'eth0 \\xff ok\\n')",
    ]
    out = network._run(cmd)
    assert out == "eth0 \ufffd ok\n"


def test_run_returns_valid_utf8_stdout_unchanged() -> None:
    cmd = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.write('eth0 10.0.0.1\\n')",
    ]
    out = network._run(cmd)
    assert out == "eth0 10.0.0.1\n"
