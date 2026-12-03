"""Execute the installer against an isolated fake machine and no system services."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def executable(path: Path, content: str) -> None:
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + content)
    path.chmod(0o755)


@pytest.fixture
def machine(tmp_path: Path):
    bundle = tmp_path / "bundle"
    commands = tmp_path / "bin"
    unit_directory = tmp_path / "units"
    app_directory = tmp_path / "app"
    etc_directory = tmp_path / "etc"
    data_directory = tmp_path / "data"
    for path in (commands, unit_directory, etc_directory, data_directory):
        path.mkdir()
    for path in ("src", "static", "deploy", "wheels"):
        (bundle / path).mkdir(parents=True)
    (bundle / "src/new-code").write_text("candidate")
    (bundle / "src/netping").mkdir()
    shutil.copyfile(ROOT / "src/netping/check_ready.py", bundle / "src/netping/check_ready.py")
    (bundle / "requirements.txt").write_text("# fake dependencies\n")
    for path in ("deploy/env.example", "deploy/ping-app.service"):
        shutil.copyfile(ROOT / path, bundle / path)
    # This fixture replaces only the privilege check and the OS-owned unit path.
    script = (ROOT / "install.sh").read_text()
    script = script.replace("[[ $EUID -ne 0 ]]", "false").replace(
        "/etc/systemd/system", str(unit_directory)
    )
    (bundle / "install.sh").write_text(script)
    old = app_directory / "releases/legacy"
    old.mkdir(parents=True)
    (old / "marker").write_text("prior good release")
    (app_directory / "current").symlink_to(old)
    (app_directory / "src").mkdir()
    (app_directory / "src/legacy-code").write_text("prior in-place code")
    old_unit = unit_directory / "ping-app.service"
    old_unit.write_text("legacy systemd unit")
    (etc_directory / "env").write_text("PING_PORT=9001\n")
    (data_directory / "ping.db").write_text("operator data")
    log = tmp_path / "systemctl.log"

    executable(commands / "python-fixture", '''
case "$*" in
  '-c import sys;'*) printf '3.12\n' ;;
  '-m venv --help'|'-c import ensurepip') exit 0 ;;
  '-m venv '*) mkdir -p "$3/bin"; cp "$FIXTURE_BIN/pseudo-pip" "$3/bin/pip"
     cp "$FIXTURE_BIN/pseudo-python" "$3/bin/python" ;;
  *) exit 20 ;;
esac
''')
    executable(commands / "pseudo-pip", '[[ $SCENARIO != deps ]]\n')
    executable(commands / "pseudo-python", 'exit 0\n')
    executable(commands / "getent", 'exit 0\n')
    executable(commands / "chown", 'exit 0\n')
    executable(commands / "install", '''
args=()
while (($#)); do
  case "$1" in -o|-g) shift 2 ;; *) args+=("$1"); shift ;; esac
done
exec /usr/bin/install "${args[@]}"
''')
    executable(commands / "systemd-run", '''
env_file=""
while (($#)); do
  case "$1" in
    --property=EnvironmentFile=*) env_file="${1#*=EnvironmentFile=}" ;;
    --) shift; break ;;
  esac
  shift
done
[[ "$env_file" = "$ETC_DIR/env" ]]
[[ $(readlink "$APP_DIR/current") == "$OLD_RELEASE" ]]
export PING_BIND_HOST=127.0.0.1
candidate=$(sed -n 's/^PING_BIND_HOST=//p' "$env_file")
if [[ -n "$candidate" ]]; then export PING_BIND_HOST="$candidate"; fi
[[ "$1" = "$APP_DIR"/releases/*/.venv/bin/python && "$2" = -I ]]
shift
exec "$FIXTURE_PYTHON" "$@"
''')
    executable(commands / "systemctl", '''
printf '%s\n' "$1" >> "$FIXTURE_LOG"
case "$1" in
  restart) [[ $SCENARIO != readiness ]] ;;
  start) [[ $(readlink "$APP_DIR/current") == "$OLD_RELEASE" ]] ;;
  *) exit 0 ;;
esac
''')

    def run(scenario: str) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{commands}{os.pathsep}/usr/bin:/bin",
            "APP_DIR": str(app_directory),
            "ETC_DIR": str(etc_directory),
            "DATA_DIR": str(data_directory),
            "PYTHON": str(commands / "python-fixture"),
            "FIXTURE_BIN": str(commands),
            "FIXTURE_PYTHON": sys.executable,
            "FIXTURE_LOG": str(log),
            "OLD_RELEASE": str(old),
            "SCENARIO": scenario,
        }
        return subprocess.run(
            ["bash", str(bundle / "install.sh")], env=env, text=True,
            capture_output=True, timeout=10, check=False,
        )

    return run, app_directory, old, old_unit, data_directory, etc_directory, log


def test_dependency_failure_does_not_replace_code_or_service(machine):
    run, app, old, unit, data, etc, log = machine
    result = run("deps")
    assert result.returncode != 0
    assert (app / "src/legacy-code").is_file()
    assert (app / "current").resolve() == old
    assert unit.read_text() == "legacy systemd unit"
    assert (data / "ping.db").read_text() == "operator data"
    assert (etc / "env").read_text() == "PING_PORT=9001\n"
    assert not log.exists()


def test_candidate_readiness_failure_rolls_back_running_release(machine):
    run, app, old, unit, data, _, log = machine
    result = run("readiness")
    assert result.returncode != 0
    assert (app / "current").resolve() == old
    assert unit.read_text() == "legacy systemd unit"
    assert (data / "ping.db").read_text() == "operator data"
    assert log.read_text().splitlines()[-4:] == ["restart", "stop", "daemon-reload", "start"]


def test_ready_release_is_selected_after_staging(machine):
    run, app, old, unit, data, _, log = machine
    result = run("ready")
    assert result.returncode == 0, result.stdout + result.stderr
    release = (app / "current").resolve()
    assert release != old and (old / "marker").is_file()
    assert (release / "src/new-code").read_text() == "candidate"
    assert (release / "release-id").read_text().strip() == release.name
    assert "ExecStartPost=" in unit.read_text()
    assert (data / "ping.db").read_text() == "operator data"
    assert log.read_text().splitlines()[-2:] == ["restart", "enable"]


def test_dedicated_non_loopback_bind_rejected_before_switch(machine):
    run, app, old, unit, data, etc, log = machine
    config = etc / "env"
    value = 'PING_BIND_HOST=192.0.2.10\nPING_PORT=9001\n'
    config.write_text(value)
    result = run("ready")
    assert result.returncode != 0
    assert "explicit non-loopback" in result.stderr
    assert (app / "current").resolve() == old
    assert unit.read_text() == "legacy systemd unit"
    assert config.read_text() == value
    assert (data / "ping.db").read_text() == "operator data"
    assert not log.exists()


def test_bundle_install_rejects_changed_archive_before_tar(tmp_path):
    archive = tmp_path / "example.tar.gz"
    archived = b"example approved bytes"
    digest = hashlib.sha256(archived).hexdigest()
    archive.write_bytes(archived + b"changed")
    tar_marker = tmp_path / "tar-called"
    executable(tmp_path / "tar", 'touch "$TAR_MARKER"\nexit 9\n')
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "TAR_MARKER": str(tar_marker)}
    verifier = str(ROOT / "tools/verify_bundle_offline.sh")
    result = subprocess.run(
        ["bash", verifier, str(archive), digest, "a" * 40, "--install"], env=env, text=True,
        capture_output=True, timeout=5, check=False,
    )
    assert result.returncode == 1
    assert "differs from release approval" in result.stderr
    assert not tar_marker.exists()

    archive.write_bytes(archived)
    result = subprocess.run(
        ["bash", verifier, str(archive), digest, "a" * 40, "--install"], env=env, text=True,
        capture_output=True, timeout=5, check=False,
    )
    assert "approved SHA-256 matched" in result.stdout
    assert tar_marker.exists() and result.returncode == 9


def test_bundle_verification_bind_source_and_use_the_verified_snapshot(tmp_path):
    import tarfile

    commit = "a" * 40
    root = tmp_path / "bundle"
    paths = {
        "install.sh": "printf 'synthetic installer reached\\n'\n",
        "source-commit": commit,
        "deploy/ping-app.service": "[Unit]\n[Service]\nExecStart=/bin/true\n",
        "deploy/env.example": "",
        "requirements.txt": "",
        "LICENSE": "",
        "README.md": "",
        "README-docker.md": "",
        "src/netping/app.py": "",
        "src/netping/check_ready.py": "",
        "static/index.html": "",
        **{f"wheels/fixture{i}-1-cp399-cp399-manylinux.whl": "" for i in range(6)},
    }
    for file, body in paths.items():
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    archive = tmp_path / "candidate.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(root, arcname="candidate")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    cmd = ["bash", str(ROOT / "tools/verify_bundle_offline.sh"), str(archive), digest]
    bad = subprocess.run([*cmd, "b" * 40, "--install"], capture_output=True, text=True, timeout=6)
    assert bad.returncode != 0 and "source commit differs" in bad.stderr
    assert "synthetic installer" not in bad.stdout
    good = subprocess.run([*cmd, commit, "--install"], capture_output=True, text=True, timeout=6)
    assert good.returncode == 0, (good.stdout, good.stderr)
    assert "synthetic installer reached" in good.stdout

    # The verifier must extract the hashed copy even if the original path changes.
    executable(tmp_path / "tar", 'printf changed > "$ORIGINAL_ARCHIVE"\nexec /usr/bin/tar "$@"\n')
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "ORIGINAL_ARCHIVE": str(archive)}
    swapped = subprocess.run(
        [*cmd, commit, "--install"],
        env=env, capture_output=True, text=True, timeout=6, check=False,
    )
    assert archive.read_bytes() == b"changed"
    assert swapped.returncode == 0, (swapped.stdout, swapped.stderr)
    assert "synthetic installer reached" in swapped.stdout


def test_bundle_builder_sources_an_approved_commit_not_dirty_worktree(tmp_path):
    import shutil
    import tarfile

    repo = tmp_path / "source"
    repo.mkdir()
    contents = {
        "pyproject.toml": '[project]\nversion = "1.2.3"\n',
        "requirements.txt": "# synthetic lock\n",
        "install.sh": "echo approved\n",
        "src/netping/app.py": "APP = 'approved'\n",
        "static/index.html": "<title>fixture</title>",
        "deploy/env.example": "PING_PORT=8000\n",
        "LICENSE": "fixture",
        "README.md": "# fixture",
        "README-docker.md": "# fixture",
    }
    for file, body in contents.items():
        path = repo / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    (repo / "tools").mkdir()
    shutil.copyfile(ROOT / "tools/build_bundle.sh", repo / "tools/build_bundle.sh")
    pip = tmp_path / "wheel-fixture"
    executable(pip, 'while [[ "$1" != --dest ]]; do shift; done\ntouch "$2/fixture-1-py3-none-any.whl"\n')

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q")
    git("add", ".")
    git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture", "commit", "-qm", "approved")
    approved = git("rev-parse", "HEAD")
    (repo / "src/netping/app.py").write_text("APP = 'dirty'\n")
    result = subprocess.run(
        ["bash", str(repo / "tools/build_bundle.sh"), "--commit", approved],
        env={"PATH": "/usr/bin:/bin", "PIP": str(pip)}, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    archive = repo / f"dist/ping-app-1.2.3-{approved}.tar.gz"
    with tarfile.open(archive) as tar:
        assert tar.extractfile("ping-app-1.2.3/src/netping/app.py").read() == contents["src/netping/app.py"].encode()
        assert tar.extractfile("ping-app-1.2.3/source-commit").read().strip().decode() == approved
    assert hashlib.sha256(archive.read_bytes()).hexdigest() in result.stdout
