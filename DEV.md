# Development

## Rule: reads are read only; control lives in one module

Everything except `fridge_gateway/control.py` only reads from the fridge.
- The poller calls only DECS getters, plus the GET endpoints of the existing dashboard and history API.
- Nothing outside `control.py` sends a set, a call with parameters, or a POST to the fridge.
- Keep it that way when you change the mapping or add data.
  - `tools/build_decs_catalog.py` drops every setter from the manual.
  - `fridge_gateway/catalog.py` accepts a URI only if it is in that getter catalogue or in `mapping.readable_uris()`.
- Use `tools/decs_probe.py --cycles 2` for live tests. It opens one session, reads, and closes.

### Control (`control.py`)

- Off unless `"control": {"enabled": true}` is written by hand in `config/gateway.json`. The dashboard cannot switch it on (`control` is not in `config.EDITABLE`).
- It opens its own WAMP session only when a logged-in user claims control, and gives control back on Relinquish, after `idleMinutes` without a command, or when the service stops.
- Writable URIs are a fixed list (`control.writable_uris()`): the `.state` of AV-01…AV-08, CP-01, FP-01, TP-01 and PTR-01; the three heater `power` URIs and two loop `setpoint` URIs; `oi.decs.proteox.state`. No setter is ever built for **OVC-AV-01**. Devices in `lockedDevices` (default `["AV-07"]`) are refused too.
- Pulse = open, wait, close, timed in the gateway (DECS has no pulse endpoint). Only from closed, 0.1 s to `pulseMaxSeconds` (5). The close is sent even when the open call failed.
- Device commands need DECS idle (manual control). A command that would make an interlock combination (`config/states/*.json`) needs `confirm: true`. Fridge states follow Table 61; Manual is always allowed.
- One command at a time. Every command, refusal, claim and release goes into the `control_log` table (`GET /api/control`).
- Read-back: after a command, `Controller._follow` reads the device's getter back over the control session at `follow_delays` (0.3, 1, 2.5, 5 s) and hands each record to `Gateway.fresh_record`. That wakes the refresh loop. `_overlay_fresh` lays these records over the polled ones for 60 s, unless a poll is newer. The page polls `/api/live` every second while it holds control (every 3 s otherwise), plus at 0.5, 1.3 and 2.8 s after a command. A push model (WAMP subscriptions in `decs_direct`) would cut the remaining delay; it is not built yet.
- `decs_direct` reconnects after `TransportLost`, or after 3 cycles with no answers, instead of polling a dead session forever.
- Dashboard: tile switches only show state. A click opens the card, and the card sends commands.
- Test only against fakes (`tests/test_control.py`). Never run control code against the fridge from a dev machine. The operator tests by hand, on valves they choose.
- The manual (p.399) asks programs to log in as `API_Controller_1`, not `Admin_Controller`. Control logs in with its own file, `backend/.private/decs_control.env` (`control.credentialsFile`, relative to `config/`). It holds `WAMP_USER=API_Controller_1` and `WAMP_USER_SECRET=<password>`. The Windows setup creates that file once, with an empty password, and never overwrites it. On a dev machine, create it yourself (`.private/` is git-ignored). With a missing file or an empty password, a claim is refused with a message that names the file. `"credentialsFile": null` falls back to the read-only decsDirect login.
- After changing `gateway.json` or `decs_control.env`, restart the gateway. For the installed service, run `Restart-Service FridgeGateway` in PowerShell as administrator, or use `services.msc` › Proteox fridge gateway › Restart. The steps for operators are in [backend/README.md › Operating the fridge](backend/README.md#operating-the-fridge-control).
- The setup puts these files in `C:\FridgeGateway`. A changed `fridge_gateway/` or `web/` reaches that folder only through a rebuilt setup: run `installer\windows\build.ps1`, then run the new `dist\FridgeGateway-Setup-<version>.exe`.

Full section, with the defaults:

```json
"control": {
  "enabled": true,
  "credentialsFile": "../.private/decs_control.env",
  "lockedDevices": ["AV-07"],
  "pulseMaxSeconds": 5,
  "idleMinutes": 10,
  "heaterMaxW": {"DRI-MIX-H": 1.0, "DRI-STL-H": 1.0, "SRB-GGS-H": 5.0},
  "loopMaxK": {"DRI-MIX-H": 45.0, "SRB-GGS-H": 80.0}
}
```

## Setup

All paths here are relative to `proteox-control/`. You need Python 3.13 and `autobahn`. Conda example:

```
conda env create -f backend/environment.yml      # env "fridge-gateway"
conda activate fridge-gateway
cd backend
python tools/configure.py --init                 # config/gateway.json from the example
```

Without conda, use `python -m venv .venv` and then `pip install autobahn`.

For the direct DECS source, create `backend/.private/decsvisa.env` with `WAMP_USER=` and `WAMP_USER_SECRET=`. Use the same user as the existing dashboard. The file is git-ignored.

Run and test from `backend/` (`.sh` versions are in `scripts/linux/`):

| Command | What it does |
|---|---|
| `scripts\windows\start.cmd` | gateway in the foreground on 127.0.0.1:8097; also serves `web/` |
| `scripts\windows\test.cmd` | unit tests, then one live refresh (`--once`) |
| `scripts\windows\test.cmd decs` | adds the bounded DECS session probe |
| `scripts\windows\check.cmd [url]` | smoke-tests a running gateway |
| `python tools/configure.py --show` | effective config, with no secrets |
| `python tools/configure.py --set-user NAME` | set the login for changing settings from the dashboard |
| `python tools/configure.py --set server.port=8098` | edit a value; the change is validated before saving |

If the installed service already uses 8097, run your dev copy on another port.

Open these pages:
- `http://127.0.0.1:8097/`: the dashboard.
- `http://127.0.0.1:8097/?sim=1`: the dashboard with simulated values (no fridge needed).
- `http://127.0.0.1:8097/concepts/flow-2d.html` and `.../flow-iso.html`: the schematic and 3D views on their own.
- `?api=http://host:8097`: add this to any page to read from another gateway.

The frontend has no build step. Edit the files in `web/` and reload the page.

## How it fits together

```
fridge (DECS WAMP, :8088 dashboard, :8090 history, water)
   -> backend/fridge_gateway   sources.py, decs_direct.py   read, merge, failover
   -> store.py                 SQLite log (history, events)
   -> api.py                   /api/live, /api/history, /api/limits, /api/flow-model, /healthz
   -> web/                     dashboard: panels, P&ID, main 3D fridge (three.js)
      web/concepts/            schematic (flow-2d) and isometric 3D (flow-iso), embedded in the P&ID panel
```

Config is layered, and later layers win:
1. `fridge_gateway/config.py` DEFAULTS
2. the system profile: `config/systems/<fridge>.json`
3. `config/gateway.json`

Settings saved from the dashboard also go into `gateway.json`. Saving needs the settings login (see below).

## Adapting to another fridge

Work through the steps in this order. Each step is a separate file, so stop where the new fridge stops differing.

### 1. Name, addresses, DECS router

```
cd backend
python tools/export_system_profile.py athena --template
```

This writes `config/systems/athena.json`. It has the same layout as `proteox.json`, with placeholder addresses. Fill in:

| Key | Meaning |
|---|---|
| `name` | Shown in the top bar and the page title (e.g. "Athena") |
| `model` | Free text, e.g. "Oxford Instruments Proteox (DECS)" |
| `fridge.dashboardUrl`, `fridge.historyApiUrl` | The fridge PC's existing dashboard (:8088) and history API (:8090) |
| `decsDirect.routerUrl`, `decsDirect.realm` | DECS WAMP router, e.g. `ws://192.168.1.254:8080/ws`, realm `ucss` |
| `water.*` | Chilled-water sensor URLs and the order to try them |
| `flowModel` | Gas-flow graph for this fridge (step 5), relative to the profile |

Point the install at the new profile:

```
python tools/configure.py --set system.profile=systems/athena.json
```

The installers ask for the same values on the "Fridge connection" page.

### 2. Endpoint mapping (UI id -> DECS URI / VISA name)

Each value has one UI id, such as `DRI-MIX-S` or `3CL-PG-05`. Each id maps to:
- `uri`: the DECS topic or getter
- `visa`: the sensor name in the old dashboard and the history API

Edit the mapping in one of three places:
- **`endpoints` in the system profile.** This is per fridge and is the usual place. Example:
  ```json
  "DRI-MIX-S": { "label": "Mixing chamber",
                 "uri": "oi.decs.temperature_control.DRI_MIX_CL.DRI_MIX_S.temperature",
                 "visa": "get_MC_T" }
  ```
- **Settings > Endpoint mapping in the dashboard.** This applies to this install only and is saved to `gateway.json`. Use **Check** to test a name before you save it.
- **`fridge_gateway/mapping.py`.** These are the code defaults. Change them only to add a new kind of value: a new tuple in `TEMPERATURES`, `PRESSURES`, `HEATERS`, `VALVES`, `PUMPS` and so on.

If the new fridge's DECS has different component names, rebuild the readable catalogue from its manual:

```
python tools/build_decs_catalog.py manual.txt     # text extracted from the "Components APIs" chapter
```

This writes `fridge_gateway/decs_catalog.json`, which contains getters only. The value picker in Settings > Panels & data lists from this file.

Labels that only show in the UI, such as "Still line" or "Condensing pressure", live in two places:
- `mapping.py` (gateway side)
- the statics at the top of the `Component` class in `web/index.html` (`GAUGE`, `SEGN`, `TEMPS`, `PUMPS`, `HEAT`, `COMP`, `PINS`)

### 3. Operating limits

Limits set the colours and the "outside limits" count. Set them per fridge in `limitDefaults` in the profile, using the same shape as `fridge_gateway/limits.py`:

```json
"DRI-MIX-S": { "sensorRange": [0.0005, 45], "better": "low",
               "profiles": { "cold": { "optimal": [0.007, 0.03], "alarm": [null, 1.5] },
                             "warm": { "optimal": [null, null],   "alarm": [null, 320] } },
               "source": "manual page / note" }
```

Users can override limits in Settings > Operating limits. `tools/gen_limits_doc.py` regenerates `docs/LIMITS.md`.

### 4. Panels and extra values

`views` in the profile controls the panels:
- `views.hidden`: built-in tiles to hide.
- `views.extra`: added DECS values, each `{uri, label, panel, pin3d}`.
  - `panel`: `temperatures` | `pressures` | `cooler` | `fridge` | `none`
  - `pin3d`: an anchor on the main 3D fridge, or `none`
  - Anchors: `ptr`, `cmp`, `ovc`, `tp`, `ghs`, `fp`, `gt`, `pg06`, `nt`, `sorb`, `plate:<id>`

Users can change the same things in Settings > Panels & data. Per-browser choices are in Settings > Display:
- which values the cooler panel shows, and the chilled water in the top bar
- which 3D labels are on
- the moving gas in the pipes

### 5. Logic map (gas flow)

The file is `config/flow/<fridge>.json`, served at `/api/flow-model`. It drives the moving-gas animation and the "carrying gas" state in all three views.

| Key | Meaning |
|---|---|
| `edges[]` | One pipe run per entry (keys below). |
| `sources`, `sinks` | Where gas enters and leaves. Each can have a `when`: `open` / `closed` (valves), `pressureAbove` / `pressureBelow` (two gauges, optional `margin` in Pa). `driven: true` moves gas by pressure alone, without a pump. |
| `manual` | The normal position of each manual valve (manual valves have no DECS endpoint). |
| `rules` | Plain-text notes. They are not executed; `flowCalc` in `flow-common.js` implements the rules. |

Each edge has these keys:
- `id`
- `a`, `b`: node names
- `seg`: the pressure side
- `valve` or `pump`: the device that opens or closes the run
- `oneWay`
- `passWhenOff`: `[gauge at a, gauge at b]` of a pump that lets gas through when stopped (turbo); it flows to the lower pressure
- `flow3d`: which pipe groups in the main 3D fridge show moving gas. The keys are `still`, `cond`, `ret`, `cptrap`, `fpcp`, `gt`, `cpgt` and `svc` (`pipeFx` and `flows` in `init3D()`).
- `d`: the SVG path of this run in the dashboard P&ID

A run carries gas when everything on it is open and it lies on a source-to-sink path that passes through a running pump (or starts at a `driven` source). The rules are in one place, `flowCalc` in `web/concepts/flow-common.js`; the P&ID and the main 3D fridge import it.

`detectProcedure` in the same file decides which procedure the live view names ("Live · Collect mix"): the DECS state first, then the valves and pumps when DECS says IDLE.

After changing the rules or the model, run `node --test backend/tests/flow.test.mjs` (Node 22.7 or newer). It replays recorded fridge states.

### 6. States and procedures

The file is `config/states/<fridge>.json` (`stateModel` in the profile), served at `/api/states`. It holds the manual's Table 60 and 61 and the procedures as data:

| Key | Meaning |
|---|---|
| `setpoints` | Every limit used below, with unit, range, default and source. Changed in Settings > State matrix; only the changes are stored, in `gateway.json` under `states`. |
| `options` | Things a fridge may or may not have (trap bypass, pre-cool loop, bottom loader). States that need a missing option are left out. |
| `conditions` | The rows of Table 60, each with a `test`: `on`, `open`, `closed`, `below` / `above` (channel, setpoint) or `loopAbove`. |
| `states` | The columns: which conditions are true. All others must be false. |
| `allowed` | Table 61: which state DECS accepts from which. |
| `procedures[].steps[]` | One entry per stage: DECS minor `codes`, `devices`, `until` and `flow` (`from` / `to` nodes of the flow model). `until` is a channel (or `channels`: every one of them, or `minus`: a - b), `<` or `>` and a setpoint; or `after`: minutes since that device took its position (steps done by hand). `byHand` applies when the step runs by hand: a setpoint name used instead, or a whole wait of its own (e.g. Condense: by hand the turbo may start once PG-02 and PG-03 are below `turboStart`; DECS waits for the tank). `onStall` names the procedure that comes next when the wait stops moving. `{setpoint}` in a `text` is replaced by its value. |
| `interlocks` | Combinations that must never be live (`when`, or `any` of several), and valves that may only be opened while a guard holds (`opening` + `unless`). `kind: limit` is a warning only; `within: true` warns within Done within of the setpoint. `grace` names a setpoint (s) the combination may last before it is flagged, timed from when its valves and pumps last moved (AV-06 is closed just before CP-01 stops). |

`fridge_gateway/states.py` works out the result for every snapshot (`stateLogic` in `/api/live`): the recognised or nearest state, the running step, what it waits for with progress, rate and time left at that rate, whether it has stopped moving, the allowed states, and what each step would change (`todo`). While DECS runs a stage, the limit comes from DECS's own text; the setpoint is used when the fridge is run by hand.

A wait counts as done within `doneWithin` (5 %) of its setpoint; while DECS runs a stage the panel still says what DECS itself waits for. It has stopped when it moved less than 0.5 % of the way in `stallMinutes` (30 min). When collecting stops like that, the next procedure is *Finish collecting by hand* (AV-05, AV-01, AV-08, AV-02, FP-01, then AV-06 and CP-01, `handStepMin` apart). Each refresh notes when every valve and pump last changed; after a restart those times come from the log.

The interlocks are checked live (shown in the state panel) and by `tests/test_states.py` against every step: no step may break one.

This only describes. For a control layer, the steps still need an order for the changes inside a step and time-outs: `devices` is a target, not a sequence.

### 7. Schematic and isometric 3D

Both views draw from one layout file, `web/concepts/flow-layout.js`:
- `PATH`: one polyline per edge id, on a 1480 x 790 grid
- `VALVES`, `PUMPS`, `GAUGES`, `RELIEF`, `SWITCHES`: positions on those lines
- `DR`, `TANK`, `TRAP`, `SP3`, `OVC`: boxes for the vessels and panels
- `HIGH`, `SERVICE`, `JUMPER`: which edges are high side, service or jumper
- `HOPS`: line crossings

The edge ids must match the flow model.

The 2D view (`flow-2d.js`) uses these coordinates directly.

The 3D view (`flow-iso.js`) maps x to X and y to Z (`MX`, `MZ`) and lifts the crossings (`RAISE`). It also needs its own meshes for vessels that change shape.

Device descriptions, manual-valve normals and the procedure previews are in `web/concepts/flow-common.js` (`DESC`, `MV_NORMAL`, `PRESETS`).

If only names or a few valves change, edit these tables by hand. For a different circuit, see the prompts below.

### 8. Dashboard P&ID and main 3D fridge

The dashboard is `web/index.html`, one file.

**P&ID drawing:** the `<svg ref="{{ pidRef }}">` block. Device ids in the drawing must match:
- the `AV`, `MV`, `PUMPS` and `GAUGE` statics
- the edge `d` paths in the flow model

**Main 3D fridge:** `init3D()`. It builds the scene from boxes, cylinders and tubes:
- frame, OVC can and plates, PTR and compressor
- GHS cabinet with the turbo, forepump, tank GT-01 and trap NT-01
- pipe groups (`segMats`)

`this.anchors` gives the 3D point for each label anchor. `pick` on a mesh makes it clickable. `ANCHOR_SEL` maps an anchor to the device card it opens.

**Footer and product name:** the top-bar name comes from the profile `name`. The footer text is plain markup in the same file.

### 9. Check

1. Run `scripts\windows\test.cmd`.
2. Open the dashboard and the two concept pages, in light and dark mode.
3. Click a device in each view. It should highlight in the others and open the same card.
4. In Settings, check that **Check** passes for each changed endpoint.

## Regenerating the views with an LLM

Do this when the new fridge has a different gas circuit or a different physical layout. Give the model the files, not a description of them. For each run:
1. Attach the files listed below.
2. Ask for complete replacement files.
3. Check the output with the steps in "Check" above.

### Inputs to attach

- The new fridge's gas-handling schematic: the manual figure, or a photo of the DECS schematic screen.
- `backend/config/flow/proteox-3cl.json` as the example format, and the new fridge's device list (valves, pumps, gauges with ids).
- `web/concepts/flow-layout.js`, `flow-common.js`, `flow-2d.js`, `flow-iso.js`.
- For the main 3D: the `init3D()` section of `web/index.html`, photos of the fridge and gas-handling cabinet, and rough sizes (frame, OVC can, cabinet, tank).
- Two screenshots of the current views (`docs/screenshots/`), so the style stays the same.

### Prompt 1: flow model and layout (schematic + isometric)

```
Attached: the gas-handling schematic of a new dilution fridge (<model>), its device list, and the
current project files for a Proteox 3CL (flow model JSON, flow-layout.js, flow-common.js,
flow-2d.js, flow-iso.js) with screenshots.

1. Write config/flow/<name>.json for the new fridge in exactly the same format as proteox-3cl.json:
   one edge per straight pipe run between junctions, valve/pump on the edge it switches, seg =
   pressure side, oneWay where gas can only pass one way, sources/sinks, manual valve normals.
   Use the device ids exactly as in the device list. List anything you are unsure of.
2. Rewrite flow-layout.js for this circuit: PATH (one polyline per edge id, orthogonal lines on
   the 1480 x 790 grid, pumping side on top, return side at the bottom, valves at the middle of
   their run), VALVES, PUMPS, GAUGES, RELIEF, SWITCHES, HIGH/SERVICE/JUMPER, HOPS for true
   crossings only, and the DR/TANK/TRAP/SP3/OVC boxes. Keep every export name and its format.
3. Update flow-common.js DESC, MV_NORMAL and PRESETS for the new devices.
4. Change flow-iso.js only where the new layout needs it (RAISE for crossings, vessel meshes,
   port3 of the dilution unit). Keep the camera, materials, theme handling and the
   watchHost / selectInHost / selKeys hooks unchanged.

Constraints: read-only display, no controls; no new libraries; keep the flat style, colours and
labels of the screenshots; light and dark theme must both work. Return complete files.
```

### Prompt 2: main 3D fridge render

```
Attached: init3D() from web/index.html (a three.js model of a Proteox
fridge: frame, OVC can with cut-away plates, PTR, GHS cabinet, pumps, tank, trap, pipe groups),
the statics it uses (PINS, ANCHOR_SEL, segMats keys), photos and rough dimensions of the new
fridge <model>, and a screenshot of the current render.

Rewrite init3D() for the new fridge. Keep:
- the helpers add/box/cyl/beam/tube, the materials object `mats` and the light/dark handling;
- the plate meshes and plateInfo for every temperature stage id in TEMPS;
- the pipe groups keyed still, cond, ovc, ptr, fp, gt, mid (the flow model's flow3d refers to them);
- `pick` on every clickable mesh, with the same kinds and ids (ptr, pump, valve, gauge, temp, heater);
- this.anchors with the keys ptr, cmp, ovc, tp, ghs, fp, gt, pg06, nt, sorb and one per plate id,
  placed where each label should point;
- the this.three object and everything after it unchanged.
Units are metres, y up, floor at y = 0. Same flat, light-grey look as the screenshot.
If a part does not exist on the new fridge, keep its anchor near the closest part and tell me.
Return the full replacement init3D() and any statics you changed.
```

After a regeneration, make sure that:
- every device id appears in the flow model, the layout, the statics and the mapping;
- clicking a part highlights it in the other views;
- there are no console errors in either theme.

## Settings login

Changing Data sources, Logging, Endpoint mapping, Panels & data and Operating limits from the dashboard needs a login. `fridge_gateway/auth.py` handles it: one user, a salted scrypt hash in `backend/.private/users.json`, sessions in memory. The setup programs set it; in development use `tools/configure.py --set-user NAME`.

The login only covers the gateway's own config. Nothing in the dashboard writes to the fridge.

## Graphs

Every detail card has a graph. `chartList()` in `web/index.html` says which channels a part can plot; a row of the card with a logged value is plotted when clicked (`plotRows()`, a dot marks it). Heater loop setpoints are logged as `<heater>:setpoint`. The last hour is kept in the page from live samples; longer windows come from `/api/history`. The 8090 API has the older history; compressor, turbo and added values exist only from when this gateway started logging them.

## Stage temperatures

The bars run over each stage's own range for the active limit profile (Settings › Stage bars › Own range, the default): 0 to the lower of its alarm limit and its sensor's top, linear; log from the sensor's floor when the optimal band would be a sliver (the mixing chamber when cold). Log puts every stage on one 10 mK – 300 K scale. `tScale()` in `web/index.html`; the scale sits in the panel's title row. Loop setpoints use the scale of the stage their loop controls.

## Branding

`web/assets/brand/`: the ProteoX Control logo for light and dark backgrounds, the PX mark (light and dark), the app tiles, `px.ico` (16 to 256 px, used for the setup, the service exe and the desktop shortcut) and `px-180.png` (browser and phone icon). All are cut from `source/branding.jpeg` (the brand sheet, 2688 x 1512): background keyed out, trimmed. `source/` also keeps the first, smaller images.

## Version

`version.txt` holds the version. The setup, the gateway (`/healthz`, `/api`) and the dashboard (About, footer) all read it, so they always match. It is the only place to change; nothing else in the repo carries the number. Change it only when a new release is decided, not for every build.

## Release

Push a `proteox-control-v*` tag (`proteox-control-v` plus the text of `version.txt`). `.github/workflows/proteox-control.yml` at the repo root then:
1. runs the tests on Windows and Linux;
2. builds `FridgeGateway-Setup-<ver>.exe` (`installer/windows/build.ps1`, bundled embeddable Python);
3. builds `fridge-gateway-<ver>-linux.tar.gz` (`installer/linux/package.sh`);
4. publishes both with `SHA256SUMS`.

`installer/windows/README.md` covers local installer builds and the test switches.
