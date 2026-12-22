# fridge-gateway

![read-only](https://img.shields.io/badge/instrument_access-read--only-2ea44f) ![python](https://img.shields.io/badge/python-3.10%2B-3776ab) ![deps](https://img.shields.io/badge/core-stdlib_only-informational) ![tests](https://img.shields.io/badge/tests-29_passing-2ea44f) ![decs](https://img.shields.io/badge/DECS_live_test-72%2F72_reads-2ea44f)

This read-only backend serves both fridge dashboards (Proteox Control and the fridge monitor / Pi kiosk). It reads the Proteox dilution refrigerator directly from the oi.DECS router and falls back to the existing Proteox Dashboard on SD2. It reads chilled water from the Pi, logs to its own SQLite file and serves one API.

**Safety:** upstream access is limited to three kinds of read:

- HTTP `GET` only. `http_client.GetClient` has no other method.
- DECS getter calls with no arguments, from a fixed allowlist (`decs_direct.assert_readable`).
- A TCP connect, used by the settings check.

The reading side never claims control, publishes or calls `set_*` procedures. It never touches the VISA socket on 33576. See [docs/API-MAPPING.md](../docs/API-MAPPING.md).

**Control** is a separate, opt-in module (`control.py`, off by default). With `control.enabled` set by hand in `gateway.json`, a logged-in user can claim DECS control and open, close or pulse AV-01…AV-08, switch CP-01, FP-01, TP-01 and PTR-01, set the heaters and request a fridge state. OVC-AV-01 has no setter at all; AV-07 is locked by default. See DEV.md › Control and `POST /api/control/*` in `GET /api`.

## Deployment roles

| PC | Runs | `decsDirect.mode` |
|---|---|---|
| **SD2** | The existing Proteox Dashboard (8088/8090) and its bridge. Unchanged. | n/a |
| **Second PC** (fridge LAN route to `192.168.1.254`) | fridge-gateway on :8097 | `primary`: reads DECS itself and uses SD2 8088 only while DECS is unreachable |

`decsDirect.mode` can be one of four values:

- `off`: the service never opens its own DECS session.
- `failover`: the session runs only while the dashboard is down.
- `always`: the dashboard is the main source, and DECS fills any gaps.
- `primary`: DECS is the main source, and the dashboard is the fallback.

## Sources

| Data | `primary` mode | Fallback |
|---|---|---|
| Temperatures, pressures, heaters, valves, pumps, PTR, switches, fridge stage, pump hours, control mode | Own DECS session (72 getters every 5 s, ~0.6 s per cycle) | SD2 8088 `/api/latest` + `/api/decs-status` |
| History (≤ 30 days) | SD2 8090 `/api/v1/data` | Local SQLite log |
| Equipment change log | SD2 8088 `/api/decs-steps` | Local `state-changes` log |
| Chilled water | Pi `GET /api/temperature` | PC2 relay, then the 8088 cache |

## Install

| | Windows | Linux / Raspberry Pi OS |
|---|---|---|
| Gateway machine | `FridgeGateway-Setup.exe` → **Gateway PC** | `sudo backend/scripts/linux/setup.sh` → **gateway** |
| Viewing machine (optional; a browser is enough) | `FridgeGateway-Setup.exe` → **Viewing PC** | `sudo backend/scripts/linux/setup.sh` → **viewer** |
| Status, logs, restart, remove | `services.msc`, `backend\data\service.log`, Settings › Apps | `setup.sh` menu |

Both ask the same questions:

1. DECS mode and addresses.
2. The DECS login: copy `decsvisa.env` or type it.
3. Port 80 or 8097.
4. The firewall.

Then they run a one-refresh read-only test and install the service. See [docs/DEPLOY.md](../docs/DEPLOY.md) for the walk-through.

- **Windows.** `FridgeGateway-Setup.exe` brings its own Python 3.13 and packages, so the PC needs nothing else. Build it with `installer\windows\build.ps1` (see [installer/windows/README.md](../installer/windows/README.md)).
- **Linux.** `setup.sh` creates `backend/.venv` and installs `autobahn` with pip, or with apt if PyPI is unreachable.

The only third-party package is `autobahn`, for the DECS session. Everything else is the Python standard library.

## Development scripts

These run the gateway from this folder without installing anything. They use the conda env `fridge-gateway`, `backend/.venv`, or `py -3` / `python3`.

| Task | Windows (`scripts\windows\`) | Linux (`scripts/linux/`) |
|---|---|---|
| Run in the foreground | `start.cmd [config]` | `start.sh [config]` |
| Unit tests + one live refresh (+ `decs` probe) | `test.cmd [decs]` | `test.sh [decs]` |
| Smoke-test a running gateway | `check.cmd [url]` | `check.sh [url]` |
| Edit or show settings | `python tools\configure.py --show` / `--set section.key=value` | same |
| Set the settings login | `python tools\configure.py --set-user NAME` | same |

Tests and checks in detail are in [docs/TESTING.md](../docs/TESTING.md). Operating limits are described in [docs/LIMITS.md](../docs/LIMITS.md).

`.private/decsvisa.env` holds the same credentials as `Proteox Dashboard\.private\decsvisa.env`. Copy the file onto the PC. Never put the credentials in chat or in git; `.private/` is git-ignored. The live DECS test on 20 December 2026 gave these results:

- 72 of 72 reads succeeded.
- All valve and pump states matched the dashboard.
- The control mode was `Remote` with no one in control.
- The SD2 bridge kept recording before, during and after the test.

## API (port 8097)

| Endpoint | Returns |
|---|---|
| `GET /api/live` | Unified snapshot: `fridge`, `control`, `temperatures`, `pressures`, `heaters`, `valves`, `manualValves`, `pumps`, `pumpGroups`, `switches`, `cooler`, `water`, `source`, `stale` |
| `GET /api/history?channel=DRI-MIX-S&range=1h` | `range` is one of `15m 30m 1h 6h 12h 24h 2d 7d 30d`, or give `start_ms`/`end_ms`. Optional `source=auto/upstream/local` |
| `GET /api/history?channel=x:<DECS URI>&range=1h` | Logged history of a value added in Settings › Panels & data |
| `GET /api/channels` | Channel catalogue and upstream mapping |
| `GET /api/events?group=operations&device=AV-07&limit=50` | DECS equipment changes |
| `GET /api/state-changes?range=24h` | Discrete changes seen by this service |
| `GET /api/health` | Health of every source and of the DECS session (cycles, last cycle), plus the local DB |
| `GET /api/decs-catalog?q=turbo&limit=60` | Readable DECS endpoints from the manual's API tables (getters only), the current `views`, and the live `extra` values |
| `GET /api/limits` | Operating limits per channel (manual defaults + overrides, with page citations), colours, active profile |
| `GET /api/config` | Settings, an `endpoints` list (id, label, url, host, port) for the settings dialog, and the allowed modes and intervals |
| `POST /api/config` | Saves settings. Use `{"fridge": {"dashboardUrl": {"host": "130.209.177.88", "port": 8088}}}`, a full URL, or `{"logging": {"intervalSeconds": 300}}` |
| `POST /api/config/check` | Tests an endpoint **without saving**. Use `{"target": "dashboard", "host": "…", "port": 8088}`; `target` is one of `dashboard`, `historyApi`, `decsRouter`, `waterPi`, `waterRelay`. For `decsRouter`, add `"login": true` to also test the DECS login |
| `POST /api/login`, `POST /api/logout`, `GET /api/session` | Settings login: `{"user", "password"}` returns a session `token`; who is logged in |
| `GET /api/states` | Recognisable states, procedures and setpoints in use. The live result is `stateLogic` in `/api/live` |
| `GET /api/control?limit=100` | Control status (enabled, who holds it, locked devices, limits) and the command log. The same status is `operate` in `/api/live` |
| `POST /api/control/claim`, `POST /api/control/release` | `{}`: claim DECS control for the logged-in user, or give it back. Only with `control.enabled` |
| `POST /api/control/command` | `{device, action, value \| seconds, confirm}`. See [Operating the fridge](#operating-the-fridge-control) |
| `GET /healthz` | 200 when the snapshot is live, else 503 |

`control` reports `mode` (Remote or Local), `inferred`, `controller` (the user holding control, if any) and `controlled`. DECS supplies these values through the read-only session-manager getters. Access through the router is always remote. If DECS is switched to local mode, it logs this session out and the feed goes stale.

`/api/config` and `/api/config/check` change only this service's own settings and never reach the instrument. Only `/api/control/*` reaches the fridge, and only when control is enabled (see below). All of them need `Authorization: Bearer <token>` from `POST /api/login`; without it they return 401.

- **Login:** one user, set by the setup program or `tools/configure.py --set-user`. Only a salted scrypt hash is stored, in `.private/users.json`. With no login set, the settings are view-only.
- **Sessions:** 30 minutes without a settings request, 12 hours at most, and none survive a restart of the service.
- **Wrong passwords:** after 5 in 5 minutes, that address has to wait.
- **Transport:** the dashboard is plain http, so the password crosses the lab network unencrypted. Use one that is not used elsewhere.

Editable settings:

- **Fridge:**
  - `fridge.dashboardUrl` and `fridge.historyApiUrl`
  - `decsDirect.routerUrl`, `decsDirect.realm` and `decsDirect.mode`
- **Water:** `water.piUrl`, `water.relayUrl` and `water.order`
- **Logging:** `logging.intervalSeconds`. Allowed values are 30, 60 (default), 300, 1800, 3600, 10800, 21600, 43200 and 86400 seconds.
- **Refresh:** `live.refreshSeconds`
- **Limits:** `limits.profile` (auto, cold or warm), `limits.colors` (ok, warn, alarm and range as `#RRGGBB`), and `limits.overrides` (`{channel: {profiles: {cold|warm: {optimal: [min,max], alarm: [min,max]}}}}`; `null` resets a channel)

- **States:** `states.setpoints` (`{id: number}`) and `states.options` (`{id: true/false}`) for the state panel and the guide; `null` resets one. They never change DECS.
- **Views:** `views.extra` is a list of `{uri, label, panel, pin3d}`. `panel` is `temperatures`, `pressures`, `cooler`, `fridge` or `none`. `pin3d` is a 3D anchor such as `cmp`, `tp`, `ptr` or `plate:DRI-MIX-S`, or `none`. A URI must be in the catalogue, which lists getters only. The defaults are the MXC and sorb loop setpoints, plus PTR helium and water-in labels on the 3D compressor.

`pumps.TP-01` also carries `speed` (Hz), `bearing` (°C) and `power` (W) from the turbo, read by the direct session.

`/api/live` also carries `ptrCompressor` (water and helium temperatures and pressures, direct session), `ups`, and `extra` (the selected view data).

Every reading in `/api/live` carries `status` (`ok`, `warn`, `alarm`, `range` or `unknown`). The snapshot also has `limits: {profile, colors, counts}`.

The settings dialog can follow this sequence:

1. `GET /api/config` returns the `endpoints` list.
2. The user edits a host or port.
3. **Check** sends `POST /api/config/check`.
4. **Save** sends `POST /api/config`.

## Operating the fridge (control)

Control is off on every install. Switching it on takes three steps on the gateway PC, as an administrator.

1. **Control login.** The setup creates `backend\.private\decs_control.env` once, with the user the Proteox manual asks programs to use (p.399) and an empty password:

   ```text
   WAMP_USER=API_Controller_1
   WAMP_USER_SECRET=
   ```

   Type the API_Controller_1 password after `WAMP_USER_SECRET=`. The `.private` folder is for SYSTEM and Administrators only, so open Notepad with **Run as administrator**, then open `C:\FridgeGateway\backend\.private\decs_control.env`. Running the setup again never overwrites this file. The read-only login (`decsvisa.env`) is not used for control.
2. **Switch it on.** Add this to `C:\FridgeGateway\backend\config\gateway.json`, inside the outer `{ }`, with a comma after the section before it:

   ```json
   "control": {
     "enabled": true
   }
   ```

   The dashboard cannot switch control on or off. Optional keys, with their defaults: `"credentialsFile": "../.private/decs_control.env"`, `"lockedDevices": ["AV-07"]`, `"pulseMaxSeconds": 5`, `"idleMinutes": 10`, `"heaterMaxW": {"DRI-MIX-H": 1, "DRI-STL-H": 1, "SRB-GGS-H": 5}`, `"loopMaxK": {"DRI-MIX-H": 45, "SRB-GGS-H": 80}`.
3. **Restart the service** (see [The service](#the-service)). Then `http://<gateway>/api/control` shows `"enabled": true`.

To use control:

- DECS must be in **Remote** mode. To operate devices directly, DECS must show **IDLE** (manual control).
- On the dashboard, log in (top right), then hold **Claim control**. Control goes back to DECS on **Relinquish**, after `idleMinutes` without a command, or when the service stops.
- Any PC that can open the dashboard can claim control. Viewing PCs install nothing and have no `gateway.json`; only the gateway PC's `gateway.json` switches control on. One browser holds control at a time.
- The switches on the device tiles only show state. Clicking a tile opens its card, and the card's buttons send the command.
- After a command, the gateway reads the device back at 0.3, 1, 2.5 and 5 s and refreshes the snapshot straight away. While a page holds control, it polls `/api/live` every second, so the new state shows within about a second.
- If a command fails with `not_authorized`, DECS has taken control back from this session, for example from its own screen. Relinquish, then claim again.

What it can do:

| Device | Actions |
|---|---|
| AV-01 … AV-08 | Open, close, and pulse. A pulse opens a closed valve for 0.1–5 s, then closes it. The gateway times it, because DECS has no pulse command. |
| CP-01, FP-01, TP-01, PTR-01 | On and off |
| DRI-MIX-H, SRB-GGS-H | Power (opens the loop), loop setpoint, off |
| DRI-STL-H | Power, off |
| Fridge | The states the state table (manual Table 61) allows from the present state. Manual is always allowed. |

What it never does:

- **OVC-AV-01:** the code has no command for it at all.
- **AV-07:** locked by default (`lockedDevices`).

Safeguards:

- A move that would break an interlock (`config/states/*.json`) asks for confirmation first.
- One command runs at a time.
- Every command, refusal, claim and release is written to the `control_log` table (`GET /api/control`).

## The service

### Windows (installed by FridgeGateway-Setup.exe)

The installed layout is:

```text
C:\FridgeGateway\
  FridgeGatewayService.exe   service host (source: installer/windows/FridgeGatewayService.cs)
  runtime\python\            bundled Python 3.13 + autobahn
  backend\                   gateway, config\gateway.json, .private\ (DECS login, SYSTEM/Admins only), data\
  web\                       dashboard
```

The service is **FridgeGateway** ("Proteox fridge gateway (read-only)"; the name predates control, which stays off unless switched on). It runs as LocalSystem, starts automatically (delayed) at boot, and restarts after a failure.

The host does two things:

- It runs `python -m fridge_gateway`, restarts it 10 s after any exit, and writes all output to `backend\data\service.log`, keeping one 10 MB backup.
- With the port-80 option, it answers on port 80 through Windows' own web listener (http.sys). It forwards every request to the gateway on `127.0.0.1:8097`. Other http.sys users, such as BranchCache on SD2, share port 80 with it.

| Task | How (Administrator) |
|---|---|
| Status | `sc query FridgeGateway`, or `services.msc` |
| Restart (after changing `gateway.json` or a file in `.private`) | PowerShell as administrator: `Restart-Service FridgeGateway`. Or press Win+R, type `services.msc`, find **Proteox fridge gateway**, right-click it, then **Restart** |
| Stop / start | `sc stop FridgeGateway` / `sc start FridgeGateway` |
| Update to a new version | run the new `FridgeGateway-Setup.exe`; settings, login and history are kept |
| Follow the log | `powershell Get-Content C:\FridgeGateway\backend\data\service.log -Wait -Tail 30` |
| Remove | Settings › Apps › Proteox fridge gateway, or `C:\FridgeGateway\FridgeGateway-Setup.exe /uninstall` |

To change the gateway's settings, log in on the dashboard (top right) and open the gear. The user name and password are set during the install; run the setup again to change them.

### Linux (installed by setup.sh)

The gateway runs in place from `backend/` with `backend/.venv`. It runs as the systemd unit `fridge-gateway` (`Restart=always`, 10 s), as the user who ran `sudo`.

| Task | How |
|---|---|
| Status, log, restart, remove | `sudo backend/scripts/linux/setup.sh` |
| By hand | `systemctl status fridge-gateway`, `journalctl -u fridge-gateway -f`, `sudo systemctl restart fridge-gateway` |

The settings login works as on Windows; `setup.sh` asks for it.

## Hosting and port 80

The gateway is a complete web server, so the API and the dashboards come from one place:

- `server.staticDir` (`../../web`) is the frontend "dist". It is plain HTML, CSS and JS with React and three.js in `web/vendor/`. There is no build step and no CDN.
- `/` is the dashboard (`web/index.html`), and `/concepts/` holds the schematic and 3D pages that it embeds. The old address `/proteox-control/` redirects to `/`.
- The pages call `/api/...` on the same origin, so no CORS or URL settings are needed. Any browser that opens the page talks to the server it came from.

Port 80, so the address has no `:8097`:

| | Front on port 80 | Gateway |
|---|---|---|
| Windows | the FridgeGateway service itself, through http.sys (setup option, on by default) | `127.0.0.1:8097` |
| Linux | nginx, installed and configured by `setup.sh` (option) | `127.0.0.1:8097` |

With a front, only port 80 is open to the network. Port 8097 is reachable from that machine only.

On SD2 a separate nginx or Apache could not take port 80, because Windows' http.sys already holds it for BranchCache. That is why the Windows service shares port 80 through http.sys instead.

[docs/deploy/nginx-proteox.conf](../docs/deploy/nginx-proteox.conf) is the same nginx setup for doing it by hand, with an Apache version in its comments.

If a frontend is ever served from a different origin, list that origin in `server.corsOrigins`.

## Layout

```text
fridge_gateway/
  mapping.py       channel catalogue (UI ID ↔ VISA sensor ↔ DECS URI) + read allowlist
  decs_records.py  DECS record decoding + unified snapshot (incl. control mode)
  decs_direct.py   own read-only WAMP session, router check
  control.py       opt-in fridge control (claim, valves incl. pulse, pumps, heaters, state); off by default
  http_client.py   GET-only client (no proxy, no redirects, size cap)
  sources.py       SD2 dashboard 8088/8090 + chilled water (Pi / PC2 relay)
  checks.py        settings-dialog connection checks
  gateway.py       refresh loop, source selection/failover, logging, history
  store.py         SQLite (readings, state_changes, health_events)
  config.py        settings, validation, host/port editing
  api.py           HTTP API
tools/decs_probe.py  bounded live DECS test with SD2 bridge health before/during/after
```
