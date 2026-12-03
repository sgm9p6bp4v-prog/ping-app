# ping.me

`ping.me` is a server-hosted LAN ping monitor with a browser interface. It stores
hosts and groups on the server, runs ping tests from the server network stack,
and shows live results through an animated web UI.

The app is meant for a machine inside the LAN: open it from a browser, add hosts,
choose the ping interval and packet count, start the test, and inspect group,
dashboard, and per-host latency views.

## Quick Start

```bash
git clone git@github.com:sgm9p6bp4v-prog/ping-app.git
cd ping-app
make install-dev
make run
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

The dashboard listens on loopback by default. See [Access profiles](#access-profiles)
for LAN access through an authenticated reverse proxy.

For realistic macOS or Windows testing, use the native runbooks in
[`README-native.md`](README-native.md). Native mode is preferred on those
platforms when the app must see physical network adapters.

## How The Test Works

The hero sentence controls the ping run:

```text
ping.me every x seconds and send y packets to the host.
```

- `x` is the interval, in seconds, between ping attempts for each active host.
- `y` is the number of ping attempts per active host before the test stops.
- The default values are `x = 1` and `y = 10`.
- `y` accepts values from `1` to `1000`.
- If `y` is empty, the UI switches it to `∞` and the test runs until the user
  presses `STOP`.

Each sample is one ping attempt. Successful and failed attempts both count
toward `y`. Disabled hosts and paused groups are excluded from the active run.

Example: with 15 active hosts, `x = 1`, and `y = 10`, the app attempts about
`15 * 10 = 150` total pings. The run lasts roughly 10 seconds, but real duration
can be longer when hosts are slow or offline because each ping can wait for the
configured timeout.

## Current Interface

The UI is a horizontal page sequence:

- **Hero**: choose the default interval for new hosts, packet count, and the
  server network interface. Use **Apply interval to existing hosts** to change
  saved intervals and see which updates succeeded. If a selected adapter
  disappears, the hero shows the automatic routing fallback until it returns.
  `START` begins the test and moves to the results page.
- **Results**: host groups are shown as animated bubbles. Hosts inside each
  bubble show their live state. Use `GROUPS / ALL` to switch between grouped and
  combined views.
- **Dashboard**: a 2x2 summary with active-host percentage, average response
  time, and sent/returned/lost packet counts.
- **Host detail**: open a host to see its current result, measurement age, and
  last successful response. The bars use measurement timestamps within the
  last sixty seconds.

Common actions:

| Action | How |
| --- | --- |
| Start or stop monitoring | `START` / `STOP` on the hero |
| Add a host | `+` floating button |
| Open host details | Click a host |
| Edit a host | Open a host and choose **Edit host** or use Shift-click |
| Pause or resume a group | Right-click the group bubble |
| Delete a group | Use the `x` control inside the group bubble and confirm |
| Switch grouped/all-host view | `GROUPS / ALL` toggle |
| Change ping interface | Click the interface line below the hero sentence |
| Move between pages | Use the large navigation arrows or controlled scroll |

## Features

- Server-side ping scheduler using `asyncio`.
- One ping packet per host sample.
- Concurrent ping limit via `PING_MAX_CONCURRENT_PINGS`.
- Initial jitter so all hosts do not ping at the same millisecond.
- Packet-limited and infinite monitoring runs.
- Network-interface discovery and selection, persisted in SQLite.
- Persistent host, group, settings, samples, events, and suggestion data.
- SQLite WAL storage with sample and event retention.
- WebSocket live sync across browser tabs.
- Group pause/resume and group deletion with confirmation.
- Automatic outage events after repeated failures, with recovery events.
- Italian and English UI strings.
- Light/dark theme persisted in browser storage.
- Offline-friendly deployment bundle with vendored frontend assets.

## Persistence

Host and group data is stored on the server in SQLite.

Development default:

```text
data/ping.db
```

Systemd deployment default:

```text
/var/lib/ping-app/ping.db
```

Restarting the web server does not delete hosts, groups, settings, or history.
Back up the SQLite database if the host list and monitoring history matter.

An address change starts a new target version. List versions with
`GET /api/hosts/{id}/targets` and add `?target_version={version}` to
`GET /api/hosts/{id}/history` for earlier samples. For earlier outage events,
use `GET /api/events?host_id={id}&target_version={version}`. At upgrade, existing
history starts at version 1 with the address saved at that time.

Use the `name` query parameter on `/api/groups` for updates and deletes and on
`/api/group-cidrs` for CIDR management. This also addresses names with slashes.

## Development

```bash
make venv          # create .venv
make install       # install runtime dependencies
make install-dev   # install runtime + test/dev dependencies
make run           # start dev server on http://127.0.0.1:8000
make test          # run pytest
make lint          # run ruff
make format        # run ruff format + black
make check         # lint + test
make lock          # recompile requirements*.txt with pip-tools
```

The current test suite contains 70+ tests.

## Access profiles

Local use needs no account. The application admits loopback peers only and
requires a loopback Host header. Keep the upstream listener on loopback where
possible.

For LAN use, configure an existing TLS reverse proxy to authenticate every
dashboard, API and WebSocket request. Set `PING_PROXY_TOKEN` to a random
URL-safe token of at least 32 characters in the protected service environment.
Set `PING_CORS_ORIGINS` to a JSON list of the exact approved origins, such as
`["https://ping.example.test"]`. The proxy must strip any client-supplied
`X-Ping-Proxy-Token` and inject its own copy after authentication, including
on upgrades. Restrict upstream reachability to the proxy. The health endpoint
is available to loopback peers. A wide bind without proxy settings fails
closed on startup. Direct access to the upstream then requires the token
regardless of the source IP. The proxy token is for the backend hop.

A legacy service environment with `PING_BIND_HOST=0.0.0.0` needs either the
loopback setting or the approved proxy settings before upgrading.

## Docker Compose (Linux LAN)

For a local Linux server, run the app with Docker Compose:

```bash
docker compose up --build
# open http://127.0.0.1:8000/ on the server itself
```

The Compose setup uses `network_mode: host` on purpose. The dashboard discovers
network interfaces and runs ICMP pings from the server's network namespace; a
normal Docker bridge network would show container interfaces instead of the host
LAN. Because host networking is used, Compose does not publish `ports:`. The app
binds to `127.0.0.1:8000`. Use the authenticated proxy profile for LAN clients.

SQLite state is stored in the named Docker volume `ping_app_data`, mounted at
`/var/lib/ping-app`. The default database path is
`/var/lib/ping-app/ping.db`. There are no runtime secrets by default; environment
values are plain Compose settings and can be adjusted in `compose.yaml`.

Useful commands:

```bash
docker compose ps
docker compose logs -f
docker compose down
docker volume inspect ping-app_ping_app_data
```

See [`README-docker.md`](README-docker.md) for the full Linux LAN Docker runbook
and the verification commands used for this setup.

## Native macOS And Windows

Docker Desktop on macOS and Windows runs containers through a Linux VM. That is
useful for testing the app image, but not for validating the physical network
interfaces of the Mac or Windows host. For those platforms, run `ping.me`
natively:

```bash
scripts/run-macos.sh
```

```powershell
.\scripts\run-windows.ps1
```

The native scripts create a local virtual environment, install runtime
dependencies, keep the SQLite database in the OS user data area, and bind the
server to `127.0.0.1:8000` by default for local access. See
[`README-native.md`](README-native.md) for launchd, Windows Scheduled Task,
firewall, persistence, and interface-selection details.

## Docker Desktop On macOS

For macOS testing with Docker Desktop, use the dedicated Compose file:

```bash
docker compose -f compose.macos.yaml up --build
# open http://127.0.0.1:8000/
```

If `8000` is already occupied on the Mac, set `PING_MACOS_HTTP_PORT`, for
example `PING_MACOS_HTTP_PORT=8003 docker compose -f compose.macos.yaml up --build`.

The macOS profile publishes host port `8000` by default and keeps a separate
SQLite volume named `ping-app-macos_ping_app_macos_data`. It is useful for
testing the app image, UI, persistence, WebSockets, and ping subprocess behavior
through Docker Desktop's Linux VM/NAT path.

This is not identical to a real Linux LAN server: the container sees Docker
Desktop's Linux network namespace rather than the Mac's physical interfaces. See
[`README-docker-macos.md`](README-docker-macos.md) for the macOS runbook,
verification commands, and limitations.

## Project Layout

```text
src/netping/
  app.py              FastAPI app factory, lifespan, static UI mount
  api.py              REST API for hosts, groups, monitoring, network interface
  config.py           PING_ environment settings
  monitoring.py       start/stop lifecycle, packet limit tracking
  network.py          interface discovery and ping binding helpers
  parser.py           ping output parsing
  pinger.py           asyncio ping scheduler
  store.py            SQLite persistence and retention
  ws.py               WebSocket fan-out

static/
  index.html          single-page browser UI
  css/                app styling and ping.me visual overrides
  js/                 vanilla JS modules
  i18n/               English and Italian strings
  vendor/             vendored frontend assets

tests/                pytest suite and ping-output fixtures
deploy/               systemd unit and environment template
scripts/              native macOS and Windows run/install helpers
tools/                offline bundle build and verification scripts
00_infos/             product notes, acceptance notes, and audits
```

## Configuration

Settings are loaded from environment variables with the `PING_` prefix.

Useful values:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PING_BIND_HOST` | `127.0.0.1` | Host/interface for the upstream listener |
| `PING_PORT` | `8000` | HTTP port |
| `PING_DB_PATH` | `data/ping.db` | SQLite database path |
| `PING_MAX_CONCURRENT_PINGS` | `64` | Max simultaneous ping subprocesses |
| `PING_DEFAULT_INTERVAL_S` | `1.0` | Default host interval for new hosts |
| `PING_PING_TIMEOUT_S` | `2.0` | Ping timeout per attempt |
| `PING_SAMPLE_RETENTION_DAYS` | `7` | Sample retention |
| `PING_EVENT_RETENTION_DAYS` | `30` | Event retention |
| `PING_MONITORING_DURATION_S` | `1800` | Legacy API auto-stop duration |

The current web UI sends a packet limit when starting monitoring. The legacy
duration setting is still used by API clients that start monitoring without a
packet-limit payload.

## Deploy On A LAN Server

Target-server prerequisites (install these BEFORE going offline — the
installer cannot fetch them on an air-gapped box):

- Debian 12 or Ubuntu 24.04 (tested matrix). Ubuntu 22.04 ships Python 3.10
  and works only with a separately provisioned Python 3.11+ passed to the
  installer via `PYTHON=python3.11`.
- Python 3.11+ matching the bundle's wheel build (`tools/build_bundle.sh
  --python-version`, default 3.11).
- The `python3-venv` package (`apt install python3-venv`) — stock
  Debian/Ubuntu server images do not include the `venv`/`ensurepip` modules,
  and `install.sh` aborts early if they are missing.

Build an offline bundle on a machine with internet access:

```bash
make install-dev
tools/build_bundle.sh --commit "${APPROVED_COMMIT:?Set the approved full commit}"
```

Record the full source commit and SHA-256 printed by the builder in the trusted
release approval. Transfer the archive separately. On the target, set
`APPROVED_SHA256` and `APPROVED_COMMIT` from that approval and run the already
trusted verifier. A missing or mismatched SHA-256 stops the command before
extraction. The verifier runs the installer from the same private snapshot
whose hash and source commit it checked.

```bash
sudo ./tools/verify_bundle_offline.sh /private/staging/ping-app.tar.gz \
  "${APPROVED_SHA256:?Set the approved SHA-256}" \
  "${APPROVED_COMMIT:?Set the approved full commit}" --install
```

The listener uses loopback by default. For LAN access, bind to a wildcard
(`0.0.0.0` or `::`) only with the authenticated proxy and its explicit origins
configured. A dedicated non-loopback address is unsupported. The installer
checks the configured bind before switching the unit or release, and the
service checks readiness over loopback on the selected release.

Defaults:

| Item | Path |
| --- | --- |
| App user/group | `ping-app` |
| Code | `/opt/ping-app` |
| Data | `/var/lib/ping-app/ping.db` |
| Environment | `/etc/ping-app/env` |
| Service | `ping-app.service` |

Inspect and control the service:

```bash
systemctl status ping-app
journalctl -u ping-app -f
systemctl restart ping-app
```

Open the app from the server:

```text
http://127.0.0.1:8000/
```

## Backup And Restore

All application state lives in SQLite. In production, back up:

```text
/var/lib/ping-app/ping.db
/etc/ping-app/env
```

Online backup:

```bash
sudo sqlite3 /var/lib/ping-app/ping.db ".backup '/srv/backup/ping-$(date +%F).db'"
sudo cp /etc/ping-app/env /srv/backup/env-$(date +%F)
```

Restore only from a standalone SQLite backup made with `.backup`, in a
restricted maintenance window. Keep archives and the rollback directory
accessible only to the operator. Save the current environment separately
with mode 0600. The database restore leaves it in place.

1. Run `python3 tools/restore_db.py verify BACKUP.db` before the window.
2. Stop `ping-app` with systemd and verify it is inactive. For Compose, stop
   the service in the applicable Compose file and verify that no container
   is using the backing database directory. Locate that directory from the
   actual bind mount or volume before proceeding. Use the same database file
   and stopped-service checks for both Compose variants.
3. Run `python3 tools/restore_db.py activate BACKUP.db ACTIVE.db ROLLBACK_DIR --service-stopped`.
   Choose a new rollback directory beside the active DB. The tool preserves
   the displaced DB and any WAL, SHM or rollback journal there before switching. If any step
   fails after that point, keep the service stopped and restore the saved set.
4. Start the bound service and check its loopback readiness plus an expected
   application record. On failure stop it again, restore the original files
   with `python3 tools/restore_db.py rollback ACTIVE.db ROLLBACK_DIR --service-stopped`,
   start the old state and repeat both checks. Keep the rollback files until
   the replacement has been accepted.

`install.sh` stages immutable code and its own virtual environment, then
switches `/opt/ping-app/current`. The unit checks readiness and the release ID
before systemd reports a successful start. Activation failure restores the
previous link and unit and restarts the previous service if it was running.
Application data stays in its own directory across upgrades.

## License

[MIT](LICENSE). Vendored libraries keep their original licenses.
