#!/usr/bin/env bash
# NetPing Dashboard — air-gapped installer.
#
# Run on the target Linux server as root from inside the unpacked bundle
# directory (the one containing this script). Upgrades stage a new release.
# The service keeps its separate /var/lib/ping-app state directory.
#
# Tested matrix: Debian 12 / Ubuntu 24.04. Python 3.11+.
# Ubuntu 22.04 ships Python 3.10 — usable only with a separately provisioned
# Python 3.11+ (e.g. deadsnakes or a vendor build) passed via PYTHON=...

set -euo pipefail

# Hardened hosts often run root with umask 027/077 — files created below would
# then be unreadable by the ping-app service user (venv/src group/other access
# stripped → systemd 203/EXEC crash loop). Force a world-readable umask.
umask 022

APP_USER=${APP_USER:-ping-app}
APP_GROUP=${APP_GROUP:-ping-app}
APP_DIR=${APP_DIR:-/opt/ping-app}
DATA_DIR=${DATA_DIR:-/var/lib/ping-app}
ETC_DIR=${ETC_DIR:-/etc/ping-app}
PY=${PYTHON:-python3}

if [[ $EUID -ne 0 ]]; then
  echo "install.sh must be run as root (try: sudo $0)" >&2
  exit 1
fi

BUNDLE_DIR="$(cd "$(dirname "$0")" && pwd)"
echo "[install] bundle dir : $BUNDLE_DIR"
echo "[install] app dir    : $APP_DIR"
echo "[install] data dir   : $DATA_DIR"
echo "[install] etc dir    : $ETC_DIR"
echo

# ---------------- preconditions ---------------------------------------------

command -v "$PY" >/dev/null || { echo "python3 not found"; exit 1; }
PY_VER=$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')

# Stock Debian/Ubuntu server images ship python3 WITHOUT the venv/ensurepip
# modules (separate python3-venv package). On an air-gapped box that cannot be
# apt-installed, so fail fast with an actionable message instead of a cryptic
# ensurepip traceback at venv-creation time.
if ! "$PY" -c 'import ensurepip' >/dev/null 2>&1 || ! "$PY" -m venv --help >/dev/null 2>&1; then
  echo "Python venv support missing: '$PY' cannot import ensurepip / run -m venv." >&2
  echo "Install the python3-venv package (e.g. apt install python3-venv) on the" >&2
  echo "target BEFORE going offline — it is a hard prerequisite of this installer." >&2
  exit 1
fi

# Bundle ships CPython wheels for one Python version (see tools/build_bundle.sh
# --python-version, default 3.11). Mismatch = pip will refuse to install the
# wheels with --no-index → silent install failure. We derive the bundle's
# target from the wheel tags: extract every cp3<minor> tag and take the
# numeric MAX. Rationale: non-abi3 wheels always carry the exact build-target
# tag; abi3 wheels (e.g. cp310-abi3-...) carry a lower-or-equal tag and
# install fine on newer Pythons — so the highest tag is the true target.
# KEEP IN SYNC: tools/verify_bundle_offline.sh duplicates this exact pipeline.
EXPECTED_PY_MINOR=$(ls "$BUNDLE_DIR/wheels"/*.whl 2>/dev/null \
  | grep -oE 'cp3[0-9]+' | sed -E 's/^cp3//' | sort -un | tail -1 || true)
EXPECTED_PY=""
if [[ -n "$EXPECTED_PY_MINOR" ]]; then
  EXPECTED_PY="3.${EXPECTED_PY_MINOR}"
fi
if [[ -z "$EXPECTED_PY" ]]; then
  # All-pure bundle — any modern Python works.
  case "$PY_VER" in
    3.11|3.12|3.13) : ;;
    *) echo "Python 3.11+ required (found $PY_VER)"; exit 1 ;;
  esac
elif [[ "$PY_VER" != "$EXPECTED_PY" ]]; then
  echo "Bundle was built for Python $EXPECTED_PY, target has $PY_VER." >&2
  echo "Rebuild bundle on builder: tools/build_bundle.sh --python-version $PY_VER" >&2
  exit 1
fi

[[ -d $BUNDLE_DIR/wheels ]] || { echo "wheels/ missing in bundle — broken archive?"; exit 1; }
[[ -d $BUNDLE_DIR/src ]] || { echo "src/ missing in bundle"; exit 1; }
[[ -d $BUNDLE_DIR/static ]] || { echo "static/ missing in bundle"; exit 1; }

# ---------------- stage a release ------------------------------------------
#
# Use absolute, simple systemd paths. Keep mutable state outside the app root.
UNIT_DIR=/etc/systemd/system
for path in "$APP_DIR" "$DATA_DIR" "$ETC_DIR"; do
  [[ $path =~ ^/[a-zA-Z0-9/_.-]+$ && $(realpath -m "$path") == "$path" ]] || {
    echo "invalid installation path: $path" >&2
    exit 1
  }
done
case "$DATA_DIR/" in "$APP_DIR/"*) echo "DATA_DIR must be outside APP_DIR" >&2; exit 1;; esac
case "$APP_DIR/" in "$DATA_DIR/"*) echo "APP_DIR must be outside DATA_DIR" >&2; exit 1;; esac
[[ $APP_USER =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ && $APP_GROUP =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ ]] || {
  echo "invalid service user or group" >&2
  exit 1
}

getent group "$APP_GROUP" >/dev/null || groupadd --system "$APP_GROUP"
getent passwd "$APP_USER" >/dev/null ||
  useradd --system --gid "$APP_GROUP" --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
install -d -o root -g root -m 0755 "$APP_DIR" "$APP_DIR/releases" "$ETC_DIR"
install -d -o "$APP_USER" -g "$APP_GROUP" -m 0750 "$DATA_DIR"

# Serialize local upgrades. The lock belongs exclusively to this installer.
mkdir "$APP_DIR/.upgrade" || { echo "another upgrade is in progress" >&2; exit 1; }
scratch="$APP_DIR/.upgrade"
current="$APP_DIR/current"
unit="$UNIT_DIR/ping-app.service"
release=""
unit_temp=""
activation_started=0
candidate_started=0
enable_attempted=0
was_active=0
was_enabled=0
previous_link=""
previous_unit=0

replace_link() {
  ln -s "$1" "$scratch/link" && mv -Tf "$scratch/link" "$current"
}

install_unit() {
  # Use a temporary file on the systemd directory's filesystem.
  unit_temp=$(mktemp "$UNIT_DIR/.ping-app.service.XXXXXXXX") || return
  if ! install -m 0644 "$1" "$unit_temp" || ! mv -Tf "$unit_temp" "$unit"; then
    rm -f "$unit_temp"
    return 1
  fi
  unit_temp=""
}

finish() {
  local result=$? recovered=1
  trap - EXIT INT TERM
  if (( result != 0 && activation_started )); then
    echo "[install] activation failed, reverting" >&2
    if (( enable_attempted && ! was_enabled )); then
      systemctl disable ping-app.service || recovered=0
    fi
    if (( candidate_started )); then
      systemctl stop ping-app.service || recovered=0
    fi
    if [[ -n $previous_link ]]; then
      rm -f "$scratch/link"
      replace_link "$previous_link" || recovered=0
    else
      rm -f "$current" || recovered=0
    fi
    if (( previous_unit )); then
      install_unit "$scratch/old.service" || recovered=0
    else
      rm -f "$unit" || recovered=0
    fi
    systemctl daemon-reload || recovered=0
    if (( candidate_started && was_active && recovered )); then
      systemctl start ping-app.service || recovered=0
    fi
  fi
  if (( ! recovered )); then
    echo "[install] automatic rollback incomplete, preserved recovery data at $scratch" >&2
    exit 1
  fi
  if (( result != 0 )) && [[ -n $release ]]; then
    rm -rf "$release"
  fi
  if [[ -n $unit_temp ]]; then
    rm -f "$unit_temp"
  fi
  rm -rf "$scratch"
  exit "$result"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -L $current ]]; then
  previous_link=$(readlink "$current")
elif [[ -e $current ]]; then
  echo "expected a symlink at $current" >&2
  exit 1
fi
if [[ -f $unit ]]; then
  cp "$unit" "$scratch/old.service"
  previous_unit=1
fi

release=$(mktemp -d "$APP_DIR/releases/release.XXXXXXXX")
chmod 0755 "$release"
cp -R "$BUNDLE_DIR/src" "$BUNDLE_DIR/static" "$release/"
install -m 0644 "$BUNDLE_DIR/requirements.txt" "$release/requirements.txt"
printf '%s\n' "${release##*/}" > "$release/release-id"

"$PY" -m venv "$release/.venv"
"$release/.venv/bin/pip" install --no-index --require-hashes --upgrade \
  --find-links "$BUNDLE_DIR/wheels" -r "$release/requirements.txt"
(
  cd "$release"
  # Check the shipped app before changing the service.
  env -i PATH=/usr/bin:/bin PYTHONPATH="$release/src" PYTHONDONTWRITEBYTECODE=1 \
    "$release/.venv/bin/python" -c 'from netping.app import app'
)
chown -R root:root "$release"
chmod -R u=rwX,go=rX "$release"

if [[ ! -f $ETC_DIR/env ]]; then
  install -m 0640 -o root -g "$APP_GROUP" "$BUNDLE_DIR/deploy/env.example" "$ETC_DIR/env"
fi
sed -e "s@/opt/ping-app@$APP_DIR@g" \
    -e "s@/var/lib/ping-app@$DATA_DIR@g" \
    -e "s@/etc/ping-app@$ETC_DIR@g" \
    -e "s@^User=ping-app\$@User=$APP_USER@" \
    -e "s@^Group=ping-app\$@Group=$APP_GROUP@" \
    "$BUNDLE_DIR/deploy/ping-app.service" > "$scratch/new.service"

# Let systemd parse the exact EnvironmentFile syntax and precedence used by
# the service. Run the bind-only preflight as the service user before changing
# the installed unit or the current release link.
if ! systemd-run --quiet --wait --collect --pipe \
    --property=Type=oneshot --property=TimeoutStartSec=10s --property=PrivateNetwork=yes \
    --property=NoNewPrivileges=yes --property="User=$APP_USER" --property="Group=$APP_GROUP" \
    --property="WorkingDirectory=$release" --property="Environment=PING_BIND_HOST=127.0.0.1" \
    --property="EnvironmentFile=$ETC_DIR/env" -- \
    "$release/.venv/bin/python" -I "$release/src/netping/check_ready.py" --check-bind; then
  echo "[install] listener preflight failed before activation" >&2
  exit 1
fi

if systemctl is-active --quiet ping-app.service; then
  was_active=1
fi
if systemctl is-enabled --quiet ping-app.service; then
  was_enabled=1
fi
activation_started=1
replace_link "$release"
install_unit "$scratch/new.service"
systemctl daemon-reload
# ExecStartPost checks the candidate release ID and writer readiness. systemctl
# returns failure if the app opens the wrong release or crashes during startup.
candidate_started=1
if (( was_active )); then
  systemctl restart ping-app.service
else
  systemctl start ping-app.service
fi
enable_attempted=1
systemctl enable ping-app.service
echo "[install] ready: ${release##*/}"
