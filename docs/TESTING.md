# Testing the fridge gateway and the Proteox Control dashboard

Every step only reads from the fridge. The only write in the whole system is `POST /api/config`, which changes the gateway's own settings and needs the settings login.

Paths are relative to `backend/`. On Windows use `scripts\windows\*.cmd`; on Linux or the Pi use `scripts/linux/*.sh`.

## 0. One-time setup

For running from this folder (development), the scripts need a Python with `autobahn`:

- **Windows:** the conda env `fridge-gateway` (`conda env create -f environment.yml`), or `py -3` with `pip install autobahn`.
- **Linux:** `python3 -m venv .venv && .venv/bin/pip install autobahn`.

Create `config/gateway.json` with `python tools/configure.py --init`. Copy `decsvisa.env` into `backend/.private/` if this machine will read DECS directly.

Installed copies (`FridgeGateway-Setup.exe`, `setup.sh`) run the same one-refresh test during setup.

## 1. Automated tests (no network)

```text
scripts\windows\test.cmd          bash scripts/linux/test.sh
```

This runs 29 unit tests: decoding, the GET-only client, the DECS allowlist, failover, the settings lock, the limits model and host/port editing. It then does one live refresh against the configured sources and prints the snapshot. To also test the direct DECS session, run `test.cmd decs` or `test.sh decs`. That needs the fridge LAN, and it prints the SD2 bridge health before, during and after the probe.

## 2. Run it locally (no hosts change needed)

```text
scripts\windows\start.cmd         bash scripts/linux/start.sh
```

Then, on the same machine:

| Check | Expected |
|---|---|
| `scripts\windows\check.cmd` or `check.sh` | `/healthz`, `/api/health`, `/api/limits` and `/` all return HTTP 200 |
| Browser: `http://127.0.0.1:8097/` | Top bar shows "Live · DECS direct" or "Live · SD2 dashboard". The values match the DECS GUI. "View only" is greyed out, and clicking a valve gives a "view-only" toast |
| Settings (gear, top right) | Endpoint rows with host and port fields, then the **Operating limits** table and colour pickers. Before logging in, everything except **Display** is greyed out |
| `http://127.0.0.1:8097/api/live` | JSON with `status` on every reading and `limits.counts` |

### Testing Settings (Check, Save, limits, colours)

1. Set a login: `python tools/configure.py --set-user test` (it asks for the password).
2. Open the dashboard, press **Log in** (top right) and log in.
3. A wrong password must be refused.
4. Press **Check** on each endpoint. On SD2 on 20 December 2026 the results were:
   - Dashboard: ✓
   - History API: ✓
   - DECS router: ✓ "login True, control mode Remote"
   - PC2 relay: ✓
   - Pi: ✗ (not routable from SD2)
5. Change a limit, for example DRI-MIX-S cold `OPT MAX` 0.02, and press **Save**. Within about 5 s the mixing-chamber row turns the warning colour, and the header shows "1 near limits".
6. Press ↺ on the row, then Save, to return it to the manual default. The colour pickers change the accent colours in the same way.
7. Click your user name, then **Log out**. Settings are view-only again.

### Simulation mode

`http://127.0.0.1:8097/?sim=1` runs the original design simulation with no live data, which is useful for UI work.

## 3. Test from another PC, by IP

Do this before touching any hosts file.

1. Gateway PC: install it with `FridgeGateway-Setup.exe` or `setup.sh`. They set the listening address and open the firewall for campus and VPN.
2. Viewing PC: run `check.cmd http://<gateway-ip>`, then open `http://<gateway-ip>/`. Add `:8097` if the gateway was installed without the port-80 option.

## 4. Test the name, after the hosts update

On the viewing PC, run `check.cmd http://proteox.quantcore.co.uk`. The results should match step 3. See [DEPLOY.md](DEPLOY.md#when-to-update-hosts) for when to make the hosts change.

## Live results (SD2, 20 December 2026)

- Gateway on SD2, dashboard source:
  - All 8 temperatures, 8 pressures, valves, pumps and heaters matched DECS.
  - Every channel was inside its optimal band.
  - The only alarm was 3CL-CP-01 service: −3001 h, overdue against the 8000 h schedule.
- Direct DECS (`primary` mode): 72 of 72 reads, and the SD2 bridge stayed `recording` throughout.
- UI was checked in headless Edge at 1600×900:
  - Live values, greyed control, the settings dialog and the limit colours all rendered.
  - A test limit change turned DRI-MIX-S yellow and 3CL-PG-04 red.
