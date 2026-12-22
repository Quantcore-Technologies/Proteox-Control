# Progress / handoff

## 2026-12-22 (19): stage bars, compressor symbol, brand sheet, operator answers
- **Stage temperatures:** bars now run over each stage's own range for the cold or warm profile (0 to its alarm limit or sensor top; log for the mixing chamber when cold). The shared 10 mK – 300 K log scale is Settings › Stage bars › Log. The scale moved from under the bars (it made the panel scroll) into the title row.
- **CP-01 in the schematic:** four chevrons squeezing in on a dot (they pulse in while running) instead of the plug-like glyph that spun.
- **Brand sheet:** all logos, the PX mark, the tiles, `px.ico` and `px-180.png` regenerated from `source/branding.jpeg` (logo 702 px wide, was 358). About and the log card take the dark-theme logo in dark mode.
- **Operator answers:**
  - AV-06 is closed just before CP-01 stops, so the compressor outlet sees no back-pressure. The deadhead interlock now waits `deadheadGrace` (60 s) before it is flagged.
  - The 5-7 kPa turbo start is on TP-01's own gauges, PG-02 (inlet) and PG-03 (outlet, the still line), not the tank. `turboStartTank` is now `turboStart`; by hand, Condense waits for both gauges below it (`byHand` as a whole wait, `channels`).
- **Next (operator):** the rest of the warm-up is being done by hand following the manual; read the log next time to record that process.

## 2026-12-22 (18): operator answers, finishing by hand, interlocks, branding
- **Operator answers** (now in `config/states/proteox-3cl.json`, marked "Operator, Dec 2026"):
  - A wait counts as done within 5 % (`doneWithin`). DECS waits are shown as "Within 5 %" with DECS's own limit underneath.
  - Mixture lost: no change for 30 min (`stallMinutes`, was a fixed 10 min).
  - TP-01 may start by hand at 5-7 kPa (`turboStart`, 7 kPa; on PG-02 and PG-03, see (19)); DECS keeps its 3 kPa in the tank.
  - AV-07 cycles until PG-04/PG-05 reach about 200 kPa (`condenseTrickle`). PS-02/PS-03 stop the pumps at 300 kPa (`switchTrip`); a warning shows within 5 % of it.
- **Finish collecting by hand** (manual Table 46 p.302 and the operator's order): close AV-05, AV-01, AV-08, AV-02, stop FP-01, then close AV-06 and stop CP-01, about 15 min apart (`handStepMin`). Each step shows a timer from when that valve or pump moved. Offered as Next when the tank stops rising.
- **Interlocks** (operator): CP-01 with AV-03, AV-04 and AV-06 all closed; TP-01 with FP-01 off or AV-02 closed; OVC-AV-01 opened while cold. Shown in the state panel; a test checks no step breaks them.
- **Open question (answered in 19):** the operator's order closes AV-06 before stopping CP-01, which briefly meets the first interlock.
- **By-hand matching:** when several steps fit and all their waits are done, the latest is taken (it took the earliest).
- **Device cards:** the series chips are gone; click a value row to plot it. Heater rows also pick the tile's value. Heater loop setpoints are now logged (`DRI-MIX-H:setpoint`).
- **Branding:** `web/assets/brand/` (logos light/dark, PX mark, `px.ico`). Favicon, top bar, About and footer ("ProteoX Control"), Setup.exe, service exe, desktop shortcut and READMEs. Cut from the pasted chat images; originals wanted.
- **Live, 22 December ~01:05:** WARMING UP / Collecting mix, tank 76.8 kPa of 84 kPa, rising 35 Pa/min (was about 170).
## 2026-12-21 (17): 1.1.1, gas flow in warm-up, state colours
- **Problem:** in WARMING UP / Collecting mix (initial) no flow was drawn. The model blocked gas at a stopped TP-01, had no source on the condensing side, and decided the tank's direction from PG-03.
- **Flow rules** (`config/flow/proteox-3cl.json`), checked against recorded pressures of 15 and 21 December and live during the warm-up:
  - A stopped turbo is an open pipe while PG-02 > PG-03 (`passWhenOff`).
  - AV-08 open makes the condensing line and trap a source. While equalising (AV-04 and AV-06 open, PG-06 > PG-05 + 500 Pa) they expand into the tank without a pump (`driven`).
  - The tank is a sink when AV-06 is open and AV-04 closed, whatever the gauges say (PG-01 and PG-05 read the same within their offset near the end). Otherwise PG-01 < PG-05.
- **Engine:** one copy, `web/concepts/flow-common.js`; the dashboard imports it. Gas can no longer go down a pipe and back up it, which had drawn the tank line backwards while condensing.
- **Detected procedure:** the view list shows "Live · Collect mix" etc. (`detectProcedure`: DECS state first, valves and pumps when DECS says IDLE). The "Collect mix" preview uses the valve set DECS ran on 21 December.
- **Fridge state card:** edge and segments take the state's colour ("Cold" keeps its own). Fixed "Waiting for Waiting for" and the raw DECS address after "Monitoring".
- **State logic** (`states.py`, `config/states/proteox-3cl.json`): manual Table 60 and 61, five procedures with 20 steps, 28 setpoints, three of them not from DECS or the manual (tank/trap equal, warm, turbo stopped) and confirmed by the operator. Manual control makes DECS show Idle, so "Only if Idle already" in Table 61 means: from manual control (operator, 21 December). Steps and limits come from DECS's own events on 15 and 21 December.
  - **State panel:** the reading DECS waits for, its limit, 20 segments, rate, time at that rate, a warning when it stops moving, the state in the table and what comes next.
  - **Guide** (P&ID panel): steps of each procedure; a click previews valves, pumps and gas flow in the P&ID, schematic, both 3D views, with the differences in orange.
  - **Settings > State matrix:** setpoints, fitted options and the live table.
  - **For the control build:** order of changes inside a step, interlocks and time-outs are not defined yet.
- **Later the same evening (operator):** P&ID section switch removed; graphs fade in the line colour or show the line only (Settings > Display); the state panel keeps Next only (state table and guide are in the Guide tab beside Log); heater tiles show power or the loop setpoint, picked by clicking that row in the heater's card.
- **Flush:** tank gas now runs back through the stopped turbo in the drawings.
- **Tests:** `backend/tests/flow.test.mjs` replays recorded states; added to CI.
- **Settings login** (replaces the admin token, which is gone): `auth.py`, `/api/login`, `/api/logout`, `/api/session`. Set in the wizard ("Settings login"), `setup.sh`, `/setuser= /passwordfile=` or `configure.py --set-user`. It changes the gateway's settings only.
- **Graphs in every card** (valves, pumps, gauges, temperatures, heaters, PTR1, chilled water, added values), also from the schematic and 3D; 1 h, 6 h, 24 h, 7 d. The pressure tiles use their full height and show one hour.
- **Turbo speed** from `3CL_TP.speed` (type E getter; read once on 21 December to learn the record), plus bearing and motor power. It leads the TP-01 card and shows on the pump tile, labels and schematic. Full speed is taken as 820 Hz, from DECS's own "> 818 Hz" condition.
- **Chilled water:** in the cooler panel, its own card, and the top bar; each can be switched off in Settings > Display.
- **Moving gas on the outside pipes** of the fridge 3D (Settings > Display, one switch for all views).
- **Server backlog** raised from 5 to 128: with several browsers opening at once, some page files were refused.
- **Testing on SD2:** four headless browsers at once left an 80 s gap in the SD2 collector at about 19:35 on 21 December. Run one at a time, at idle priority.
- **Version:** only `version.txt` carries the number. Do not raise it until the user names a new one.
## 2026-12-21 (16): 1.1.0, dashboard at /, repo split per app
- **SD2 install check (1.0.0):**
  - The service, port 80 (http.sys) and 8097 all answered.
  - `proteox.quantcore.co.uk` failed with NXDOMAIN because the Gateway PC role never wrote a hosts entry for itself, and the name has no public DNS record.
  - Fix in 1.1.0: the gateway install writes `127.0.0.1 <name>` and adds a desktop shortcut. Uninstall removes both. `fridge_setup.py` now does the same on Linux.
- **Dashboard at `/`:**
  - `builds/proteox-control/` and `builds/concepts/` became `web/` and `web/concepts/`; the landing page is gone.
  - `staticDir` is now `../../web`.
  - `/proteox-control/...` redirects (302) to `/...` with the query string kept.
  - Setup removes the old `builds/` folder on update.
- **Icons:**
  - The design-system bundle fetched Lucide icons from unpkg, so they were blank or slow offline and in headless shots.
  - The 110 icons in use are now in `web/vendor/lucide/` (ISC licence included). `_ds_bundle.js` tries them first and falls back to the CDN.
- **Repo layout:**
  - `proteox-control/` holds backend, web, installer, docs, README, DEV.md and this file.
  - `design/` holds the two design-tool projects and the logo.
  - The root README is an index.
  - `.gitignore` patterns now match at any depth.
  - The workflow is `.github/workflows/proteox-control.yml`. It runs only on changes under `proteox-control/`, and its tags are `proteox-control-v*`.
- **1.1.0 rebuilt (same number, at the user's request):**
  - The user's reinstall had used `C:\FridgeGateway\FridgeGateway-Setup.exe`, the copy that 1.0.0 leaves in the install folder. The installed files were still 1.0.0.
  - The gateway PC's hosts entry now points to a loopback alias, default `127.80.0.1` (wizard field "Name points to", `/localip=`, registry `LocalIp`), so `127.0.0.1` / `localhost` are left alone. Uninstall removes it.
  - The port-80 front uses the http.sys weak wildcard `http://*:80/`, so another program's explicit host registration (e.g. `localhost:80`) takes precedence.
  - **One version:** `proteox-control/version.txt` → `build.ps1` default → `<install>\version.txt` → `fridge_gateway.__version__` → `/healthz` → dashboard About and footer. CI fails a tag that doesn't match `version.txt`.
  - **Admin token hidden in installed builds:** with no token, the gateway tabs in Settings are read-only (disabled `fieldset`, banner pointing to the setup program), and the token field and Save are hidden. The token still works for development (DEV.md).
- `FridgeGateway-Setup-1.1.0.exe` built. A quiet `/nosystem` install and the service-host proxy test passed: `/`, the redirect, concepts, icons and `/api/live` all answered. 33 unit tests pass.

## 2026-12-21 (15): display choices, repo packaging, CI, docs
- **Cooler panel:** by default it shows only Water in and High side.
  - The other compressor values can be switched on per browser in Settings › Display (`prefs.compShow`).
  - The PTR1 card, opened by clicking PTR1 or its labels, always lists every compressor value.
- **3D labels:**
  - Every built-in and added label can be hidden in Settings › Display (`prefs.pinsOff`; added labels use `x:<uri>`).
  - Added labels (PTR He, PTR water in) now open the card for their anchor (`ANCHOR_SEL`).
- **Repo:** root `.gitignore` and `.gitattributes`.
  - Ignored: secrets, `gateway.json`, data, build output, the manual PDF, design-project uploads, `temp.md`, `prompt.md`.
  - Line endings: LF for `.sh`/`.py`, CRLF for `.cmd`/`.ps1`/`.cs`.
- **CI:** `.github/workflows/build.yml` runs the tests (Windows and Ubuntu) and builds the Windows installer and `installer/linux/package.sh` (tar.gz). On a `v*` tag it also makes a GitHub release with `SHA256SUMS`. Not yet run on GitHub.
- **Docs:**
  - `README.md` (short).
  - `DEV.md`: dev setup, adapting to another fridge, LLM prompts for regenerating the schematic, isometric and main 3D views.
  - `docs/screenshots/`.
- `FridgeGateway-Setup-1.0.0.exe` was rebuilt with these UI changes.

## 2026-12-21 (14): installers replace the scripts, port 80 without nginx on Windows
- **Port 80 on SD2:** http.sys (PID 4) holds port 80 for BranchCache (`PeerDistSvc`, URL `+:80/116B50EB-…/`), so nginx or Apache cannot bind it there.
  - Decision (user): the Windows service serves port 80 itself through http.sys (`HttpListener` on `http://+:80/`). It forwards to the gateway on `127.0.0.1:8097` and coexists with BranchCache.
  - On Linux, `setup.sh` sets up nginx instead.
- **Windows: `FridgeGateway-Setup.exe`** (decision: setup.exe wizard, not MSI; Python bundled).
  - `installer/windows/`: `Setup.cs`, `FridgeGatewayService.cs`, `setup.manifest`, `build.ps1`, README.
  - `build.ps1` bundles the official Python 3.13.17 embeddable build plus pinned wheels (autobahn 26.11.2, txaio, cryptography, cffi, pycparser, hyperlink, idna, cbor2, msgpack, ujson). It compiles with the built-in .NET 4 `csc` into one exe of about 18.5 MB in `installer/windows/dist/` (git-ignored).
  - Wizard pages: Gateway PC / Viewing PC / Remove, then folder, fridge connection, DECS login, web access, summary, progress and finish.
  - **Gateway install:** the test refresh, `sc create` with delayed auto start and restart actions, `icacls` on `.private`, a firewall rule for port 80 from campus and VPN, and an Add/Remove Programs entry. Updates keep config, `.private` and `data`.
  - **Viewer:** the hosts line (with backup), `flushdns` and a desktop shortcut. Gateway detection checks that `/healthz` contains `"service"`, because SD2's http.sys answers 404 on port 80.
  - Also `/quiet` (IT), `/uninstall`, and the test flags `/nosystem` and `/screenshots`.
  - Tested without admin rights:
    - all pages rendered;
    - quiet install, update, uninstall and purge in a scratch folder (test refresh read MXC ≈ 24 mK);
    - the service host proxied on `localhost:8099` (static, API, history, 301, HEAD, 404, POST 403, 502 when the gateway is down, 30 parallel requests).
  - Bundled Python passes the 33 unit tests.
  - The real install (service, firewall, registry) needs Administrator and has not been run.
- **Linux: `backend/scripts/linux/setup.sh`** runs `fridge_setup.py`, a whiptail menu (or `dialog`, or plain prompts):
  - **gateway:** venv + autobahn (pip, or apt if PyPI is unreachable), settings, DECS login, test, systemd unit, nginx on port 80 with `default_server`, ufw.
  - **viewer:** `/etc/hosts` and the Pi kiosk autostart (XDG and labwc).
  - **status, logs, restart, remove.**
  - `--dry-run` was tested on Windows with a `pwd` stub.
- **Shared `backend/tools/configure.py`:** `--init`, `--set section.key=value` (validated by loading `Config`, file left unchanged on error) and `--show` (no secrets). Used by both installers.
- **Removed scripts:**
  - Windows: install, service-install/remove, firewall, hosts-add, `scripts\windows\service\`.
  - Linux: install, service-install/remove, firewall, hosts-add.
  - `run.ps1`.
  - Kept as development scripts: start, test, check, `_python`, `kiosk.sh`.
- **Docs:** `backend/README.md` (Install, The service, Hosting and port 80), `docs/DEPLOY.md` (rewritten around the installers), `docs/TESTING.md`, `docs/deploy/nginx-proteox.conf` (reference).

## 2026-12-21 (13): dark mode for the views, Windows service, deployment docs
- **Dark mode, 2D schematic:**
  - Idle lines are light grey (open about #8D99A5, shut darker), no longer near-black.
  - Vessels, flanges and plates are light grey (#C3CDD5). Shut valves and stopped pumps are dark fills with grey outlines.
  - Lime surfaces (open valves, running pumps) always carry black ink. The banner and callouts are black with a border.
  - Light mode checked for regressions.
- **Dark mode, 3D:**
  - Steel is lighter (#8B97A3), with a brighter hemisphere light and softer shadows (0.22).
  - Closed pipes and shut valves are mid grey. Chips have visible borders.
- Checked standalone (live and preview) and inside the dashboard, expanded, in both themes.
- **Windows service** replaces the Task Scheduler variant:
  - `scripts\windows\service\FridgeGatewayService.cs` is compiled by `service-install.cmd` with the built-in .NET 4 `csc.exe`, so nothing is downloaded.
  - Service `FridgeGateway`: LocalSystem, delayed auto start, `sc failure` restarts. The host restarts Python 10 s after any exit, logs to `data\service.log` (10 MB rotation) and stops the child on service stop.
  - The admin token is set through the service's registry `Environment` value.
  - Added `service-remove.cmd` and `service-remove.sh`; `service-run.cmd` is gone.
  - The host was tested in `--console` mode on :8098: API and static pages answer, a killed child restarts after 10 s, and stopping leaves no child behind.
  - Found and fixed in testing: the child needs its own stdin, otherwise Python hangs at start in `--console` mode.
  - Not installed on SD2; that needs Administrator.
- **Docs:**
  - `backend/README.md`: Windows and Linux install, service commands, and why no Apache or nginx is needed (the gateway serves `builds/`, which has no build step).
  - `docs/DEPLOY.md`: gateway PC steps, viewing PC and hosts steps, updating, optional port 80.
  - `docs/deploy/nginx-proteox.conf`: optional proxy, with the Apache version in its comments. Port 80 on SD2 is held by `http.sys`.
- **Open:**
  - Build 2 (fridge monitor / Pi kiosk) is not started.
  - The user's :8097 gateway still runs from `start.cmd` with the code from before the renames. Restart it, or install the service.

## 2026-12-21 (12): flat Swiss schematic, views follow the dashboard, P&ID stretch fixed
- **2D schematic (`flow-2d.*`, layout rewritten in `flow-layout.js`):**
  - Flat, no shading; 1.5 px corners on every shape. The dilution unit is a tall rectangle.
  - Valves sit at the middle of straight runs (no extra bends). Only two crossings bridge: MV-03 × RV-02 and AV-06 × AV-08.
  - Gauge readings sit above the line as a big number with a small unit, coloured by limit grade (same colours as the dashboard).
  - Stage temperatures show a 2 h trend line under each reading (`/api/history` with `start_ms`/`end_ms`, refreshed every 60 s).
  - The GT-01 tank fills with gas in proportion to PG-01 / 84 kPa.
  - Text scales with the panel size.
- **3D:**
  - 3SP-PG-01 sits between 3SP-MV-02 and 3SP-MV-01 (manual Fig. 48).
  - Tank area spaced out; relief valves are mounted on their line or vessel.
  - The tank turns blue as it fills.
- **Both views inside the dashboard:**
  - Settings › Display now holds the 3D options (shadows, dotted grid, labels). The ⚙ menu is hidden when embedded; the standalone page writes the same `fridge-ui-prefs` keys.
  - Both views use the dashboard's significant-digits setting and the same SI formatting.
  - Collapsed panel: no grid, tools or hover; a click expands it. The 3D view keeps the MXC chip.
  - The part selected in the device list gets a blue frame (2D) or a blue box plus a framed label (3D).
  - Clicking a part opens the dashboard's detail card, as in the P&ID. Esc works inside the frame.
- **Dashboard P&ID:**
  - Expanding now uses an attachment-aware stretch: symbols stay on their lines, stubs follow, labels keep their anchors. Checked at 1280×720, 1366×768 and 1920×1080.
  - 3SP topology fixed to Fig. 48.
  - Label clashes fixed: MV-03, AV-03 (was under CP-01), MV-02/04/05/06 (pushed off their handles) and FP-01. The DR box label now has a halo.
- **Dashboard styling:**
  - Log rows are square (accent kept). Buttons use an 8 px radius.
- **Names (user):**
  - PG-03 is "Still line" (was Cross-over / Tank line).
  - PG-05 is "Compressor output pressure" (was Compressor exhaust).
  - PG-06 is "Condensing pressure" (was Cold trap).
  - Changed in `mapping.py`, `config/systems/{proteox,athena}.json` and the dashboard gauge names. Narrow pressure tiles show "Comp. output" and "Cond. pressure".
- **Tank full = 84 kPa (user, was 87):**
  - Used for the fill in 2D, 3D and the P&ID GT-01 bar, and for the collect-mix texts.
  - GT-01 warm optimal band upper limit set to 84 kPa. The alarm stays at 87 kPa (manual).
- **Gateway restart needed** (labels, limits) on :8097.
## 2026-12-21 (11): schematic and isometric on the design system, embedded in the dashboard
- **Shared layout `builds/concepts/flow-layout.js`.** The 2D schematic draws it directly; the 3D maps x → X and y → Z, so both views always match. `flow-common.js` keeps the flow engine and procedure presets. `concepts.css` holds the shared page styles on the dashboard's design-system tokens (Inter, ink, accent lime, status colours, light and dark themes).
- **2D schematic:**
  - Scales to fit any screen (no fixed width).
  - Gauge readings sit inside the line itself. Valve names and states are on hover only.
  - Lines merge at junction dots; only true crossings (AV-08 line × tank line, MV-03 × RV-02) get a bridge arc.
  - The AV-08 / trap / MV-06 lines are drawn as mixture lines (they can circulate gas). Manual jumpers turn solid when they carry gas.
  - New vessel art: cryostat can with a flange and stage temperatures, gas cylinder on saddles with a fill level, LN₂ dewar with a coil.
  - Flow call-outs appear only in procedure previews.
  - Scrollbars are thin accent-coloured lines.
- **3D:**
  - Rebuilt from the shared layout, in the same design system.
  - Steel vessels: cryostat can, gas cylinder, dewar.
  - Crossings are raised (MV-02, MV-03, RV-02, AV-08 line).
  - Label chips styled like the dashboard's pins, on isometric leader lines.
  - Only the dilution unit and call-outs are labelled in small embedded panels.
- **Dashboard:**
  - The P&ID panel now has tabs: **P&ID** (the original, kept for future control) | **Schematic** | **3D**. The latter two embed `../concepts/*?embed=1&theme=…` (read-only, compact view selector), in both the collapsed and expanded panel.
  - The app scrollbars are thin accent lines.
## 2026-12-20 (10): schematic restyled (2D), isometric view controls (3D)
- **2D (`builds/concepts/flow-2d.html`):** the pressure-axis map is replaced, as the user asked.
  - It now draws the manual's Fig. 48 topology, turned landscape: the pumping trunk is on top, the high-pressure trunk below, and the GT-01 mixture tank sits on the vertical tank line between them (AV-07 out, AV-06 two-way, MV-05, MV-06, RV-02). The cleaning loop is a subset of the main loop.
  - Lines follow Bluefors-style colours, by pressure side:
    - thick dark blue: high-pressure side
    - medium blue: low-pressure pumping side
    - orange: service / vacuum
    - dashed grey: N.C. jumpers
  - Moving white arrows show flow; faded = open but not flowing; faint = closed off.
  - Valves are one-way symbols (triangle + seat bar). AV-01, AV-06 and MV-05 use a two-way symbol. MV-06 points into the tank.
  - Dilution unit drawn as a cylinder with the plate temperatures; gauge pills; small relief valves; pressure-switch interlocks; 3SP panel; OVC.
- **Flow model:** AV-06 is no longer `oneWay`. The user confirmed mix can also leave the tank through it.
- **3D (`flow-iso.html`):**
  - true isometric (35.26° elevation), rotated in 90° steps (⟲ ⟳ / Q E); drag pans
  - View settings: shadows (lighter, shadow catcher at 13 %), pressure floor bands (off by default), dotted isometric grid
  - labels on leader lines that rise vertically and then run along an isometric axis, with collision avoidance
  - one-way valve bodies (cone + seat disc)
- **Next:** once the 2D schematic is approved, rebuild the 3D layout from the same coordinates.
## 2026-12-20 (9): flow visual concepts from the manual (pressure map 2D + 3D twin)
- **Source:** the topology was checked against manual Fig. 48 (p.68). This fridge has **no NT-01 bypass**; user confirmed. The procedures were read from:
  - condensing (§8.1.2.3)
  - circulating and the bypass rules (§8.1.2.4, Table 26)
  - collect mix (§8.1.3.1)
  - scrubbing and returning the mixture (§11.4.1)
  - cold-trap cleaning (§8.2.7.1)
  - relief valves (Table 1)
  - pressure switches (Table 2)
- **`builds/concepts/flow-common.js`:** shared flow engine, procedure presets, stream colours, pressure ramp and device descriptions. Both views use it.
- **`builds/concepts/flow-2d.html` (pressure map, flat):**
  - The loop is drawn in flow order, and **height is the live pressure on a log scale**. Running pumps show their lift ratio (TP-01 ×~190, FP-01 ×~105).
  - Lanes below the loop:
    - Mixture storage: AV-07 outlet rises to the pumping side; AV-06 return drops from the compressor side.
    - Trap / service: NT-01 outlet, MV-06, AV-08.
  - The condensing line closes the loop through a small black-box dilution unit.
  - Normally-closed manual jumpers (MV-02, MV-03, RV-02) are dotted.
  - OVC sits on the same pressure axis.
- **`builds/concepts/flow-iso.html` (3D twin, three.js orthographic):**
  - Thin pipes; flowing ones carry moving chevrons in the stream colour.
  - Floor bands are coloured by the nearest gauge.
  - Valve bodies show AV / MV / RV; pumps spin when running.
  - Labels are limited to the key ones (gauges, pumps, vessels, streams), with collision hiding. Every device has a hover tooltip.
- **Modes in both views:** Live, Condensing, Circulating, Bypass on, Collect mix, Scrub mix, Return mix, Clean traps. Every procedure is labelled "procedure preview · not live", with the manual reference.
- The profiles were re-exported. The flow model's MV-05 inference was removed, and AV-06 / AV-07 are now `oneWay`.
- Still to do: choose which view goes into the dashboard's P&ID panel. `flow-loop.html` is superseded by `flow-2d.html`.

## 2026-12-20 (8): P&ID proportions, tile wrapping, flow-map concept
- **Expanded P&ID:** about 8 % side margins and a vertical stretch to about 96 % of the height (up to ×2.8). The CP-01 / instrument rows are now spaced out vertically.
- **Manifold pressure tiles:** names wrap, values wrap under the unit, and the font is slightly smaller. The OVC / compressor exhaust tiles no longer overflow.
- **Concept `builds/concepts/flow-loop.html`** ("circulation loop map"), live and read-only.
  - The ³He circuit is drawn as one loop against temperature:
    - pumping up the right column
    - the warm top run (FP-01, then CP-01 or the AV-03 bypass as parallel tracks)
    - the NT-01 LN₂ trap on the return
    - the condensing line down through the plates (to scale by stage, live temperatures)
    - MXC → still closing the loop
  - GT-01 sits inside the loop (AV-07 out, AV-06 back), with the service line dashed while closed. The OVC can is graded by vacuum.
  - It uses the same flow model and rules as the P&ID. Pending user feedback before it goes into the dashboard as a P&ID mode.

## 2026-12-20 (7): log viewer, About / copyright, P&ID height
- **Log viewer.** The expanded P&ID side column has a Devices | Log switch.
  - Log lists every DECS equipment and state change recorded on SD2 (`/api/events`, up to 2000), with date and time to the second, device, action, from → to, and the fridge state.
  - Filter by Valves / Pumps / Heaters / Fridge state / Other, or by text. It refreshes every 30 s while open.
  - "All logs" under the fridge card opens it.
- **About.**
  - A white card in Settings → About: Quantcore logo, "Proteox Viewer & Control System", version (`Component.VERSION` = 0.7.0), "compatible with the Proteox family" with the Proteox and Quantum Design Oxford logos, "Built by Wridhdhisom Karar", "© Quantcore", and a trademark note.
  - Compact versions appear at the bottom right of the Settings footer and under the log list.
  - A thin status line at the bottom centre of the dashboard opens it. It uses the white logo in dark theme.
  - Assets are in `builds/proteox-control/assets/`.
- **Expanded P&ID** is stretched vertically to fill about 95 % of the panel height (the zoom stays capped at 1.25×).

## 2026-12-20 (6): user answers applied, layout for small screens, panel visibility

**Decisions from the user, applied**
- **Own DECS value wins conflicts.** `decsDirect.preferOwn` (default true): in failover mode the session reads all mapped channels, and a fresh, valid own reading beats the dashboard's VISA value. Endpoint mapping flags disagreements. PG-01 is the only one; DECS itself alternates between 11.16 and −89.59 Pa.
- **MXC floor ≈ 7 mK.** The optimal band is now 7–30 mK. Grading uses a log scale whenever values are positive (PT1 300 → 50 K, pressures).
- **Manual valves have no DECS endpoint.** MV-05 is N.O. and MV-06 is N.C., at their normal positions. The MV-05 inference rule was removed.
- **AV-07 is the GT-01 outlet** (PG-03 sits after it) and **AV-06 is the return to GT-01**. Both are now `oneWay` edges in `config/flow/proteox-3cl.json`.
- **Dead-end branches are pruned** before flow is traced. The trap/service line no longer lights up when AV-08 and MV-06 are closed.
- **Athena** uses the same flow model (NT-01 bypass confirmed). The profiles are re-exported with `better`, `fill` and `flowModel`.

**UI**
- **Collapsible panels.** Fridge state, pumps, cooler, automated and manual valves, switches and heaters each have a chevron header. The bottom dock collapses to a slim bar, from the toolbar button or the chevrons. Fold state is remembered per browser.
- **Small screens** (< 1500 px wide or < 880 px tall):
  - Pumps, cooler, manual valves, switches and heaters start folded.
  - The bottom dock is lower, and docks are 272 px wide.
  - The temperature list scrolls.
  - The camera re-fits, so the fridge grows as panels fold.
- **Settings → Panels & data** (replaces "Data in views"):
  - Per panel, tick or untick built-in values. This sets `views.hidden`; hidden values are still read and logged.
  - Values added from DECS go to the selected panel and can also be pinned as a 3D label.
- **Settings → Endpoint mapping** (was "Endpoint names"):
  - Columns: shown as, DECS URI, dashboard id, current value, and *read via* (with conflicts).
  - Explains that a wrong name shows up as —.
- **Other fixes**
  - The OVC-AV-01 status dot stays inside its tile.
  - The dark-mode grid is near-white.
  - The expanded P&ID is stretched vertically (×1.35–1.6), and flow overlays carry the same stretch.
  - 3D extras fall back to the built-in PTR compressor value when an added URI is unavailable.

**Note:** the gateway on :8097 (PID 9004) runs the old code with DECS direct `off`. That is why PTR He / water in show "—" and Endpoint mapping is empty. Restart it with `start.cmd`.

33 tests pass.

## 2026-12-20 (5): P&ID topology and flow model, UI fixes, value logic

**Schematic and flow**
- P&ID and 3D were redrawn to match the DECS schematic:
  - GT-01 goes via AV-07 to the FP-01 line.
  - The return runs from the bottom of CP-01 via AV-06 to the base of GT-01.
  - AV-08 connects NT-01 to the 3SP service line, joining just before AV-02.
- Flow comes from a generic edge graph, `backend/config/flow/proteox-3cl.json`, served at `GET /api/flow-model`. It is referenced from the system profile (`flowModel`).
- Every lit path follows open valves and running pumps, including the AV-03 bypass.
- MV-05 is inferred closed when AV-07 is open and |PG-01 − PG-03| > 100 Pa.
- Expanded P&ID:
  - The panel is 90 % opaque.
  - The zoom is capped at 1.25×, so symbols and text stay normal size.
  - The bottom fade is removed while expanded.
  - Overlapping labels (TP-01, FP-01, MV-01) were moved.

**UI fixes**
- Buttons were dead because `window.__resources` stopped the runtime re-reading camelCase props. React now loads from `vendor/` script tags.
- Settings is now a viewport-sized dialog with side tabs: Display, Data sources, Logging, Endpoint names, Data in views, Operating limits. The token, the note and Save sit in a fixed footer. Esc closes it.

**Value logic (user)**
- All values use SI prefixes (mK, mPa, kPa, MPa, µW, kΩ …).
- One "Significant digits" setting (API / 2 to 5) now applies to every value and keeps trailing zeros, so 5 digits gives 52.535 K and 24.873 mK.
- Per-channel `better` direction, editable in the Operating limits tab:
  - low: stages, vacuum, exhausts.
  - high: service hours.
  - band: everything else.
- Each reading carries a `grade` from 0 to 1, and colours shade green → yellow → red from it.
- Pressure fills:
  - Vacuum % on a log scale for OVC and PG-02 (OVC 40 mPa ≈ 91 %).
  - Linear vacuum % for PG-04/05/06.
  - Pumps fill from their gauge the same way.
- PTR stage 1 and 2 in the cooler card are coloured.
- 31 tests pass.

## 2026-12-20 (4): control-system audit, compressor/UPS data, "Data in views"

**Audit of Proteox Control in live mode (fixed)**
- State card: shows the DECS stage plus the real plant condition ("Circulating · bypass on", MXC). The simulated cooldown prerequisites are gone.
- P&ID flow follows the real valve and pump states.
- Popovers show DECS target, health, update time, runtime, service hours and limits, and offer no control actions.
- Pressure switches decoded (manual p.408). UPS badge is live (`AUX_UPS.state`).
- Pressure sparklines are seeded from 30 min of history. The event log is seeded from DECS operations recorded on SD2.
- "Change state" is greyed. Settings has a logging-interval selector and per-source health.
- Gateway now binds the port exclusively on Windows. Before, Python's SO_REUSEADDR let two gateways share :8097 silently.

**PTR compressor (user)**: the chilled-water reading also comes from the PTR compressor, which also reports helium temperatures.
- The manual's API (pp.381-384) lists compressor getters.
- Live probe (`tools/ptr_probe.py`): this fridge has an **SHI F-100**. Water in 11 °C, out 31/32 °C, helium 55/14/16 °C, high 2.19 MPa, low 0.47 MPa.
- Shown in the cooler card (with ΔT water), the header and the 3D view. Logged, and limit-coloured with **provisional** limits (the compressor manual was not provided).

**Data in views (user)**
- `tools/build_decs_catalog.py` builds `decs_catalog.json` from the manual's Components API tables: 239 getters, with setters excluded.
- Settings → Data in views: search the catalogue, add a value to the Temperatures, Pressures, Cooler or Fridge panel and/or as a 3D label, rename it, or remove it.
- Defaults: MXC and sorb loop setpoints (temperatures), PTR helium and water in (3D compressor).
- Values not recorded by SD2 need the direct session (`primary` or `always`).

**Verified live** (port 8098 test instance, now stopped):
- Extras: turbo speed 820, turbo bearing 34 °C, PTR low side, setpoints off.
- 29 tests pass. Headless Edge screenshots of the main view and Settings.

**Answer to "is the control system fully built?"**: as a **view-only** build, yes (see the list below). It does not control anything, by design.

**Still open**
- Login / password dialog and claiming control (future build).
- Dashboard 2 (fridge monitor + Pi kiosk).
- Running the Linux scripts on a real box.
- Tuning the derived and provisional limits.
- SD2's history API answered HTTP 503 (stale sync) at 16:0x on 20 December 2026. That is on the existing system, not in this repo.

## 2026-12-20 (3): dashboard 1 live, limits from the manual, scripts, docs

**Done**
- `builds/proteox-control/` is the deploy folder for dashboard 1, served by the gateway at `/proteox-control/` (`server.staticDir: ../../builds`). `builds/index.html` is the landing page.
  - The `simStep()` simulation is replaced by `/api/live` polling (3 s).
  - Login (Admin_Controller) and Hold-to-claim are greyed out and inert.
  - Header: DECS stage, source badge, chilled-water badge, and health from the limit counts.
  - Heaters show live power and setpoint. DECS state changes go to the event log.
  - `?sim=1` gives the old simulation; `?api=http://host:8097` uses a remote gateway; `?settings=1` opens Settings.
  - React 18.3.1 (SRI-matched) and three.js 0.160 are vendored, because CDN access from SD2 is intermittent.
- Settings dialog (gear icon):
  - Endpoint host/port fields with Check, Save and the admin token.
  - An **Operating limits** editor: auto/cold/warm profile, four accent colours, and per-channel optimal and alarm min/max for each profile, with ↺ to reset to the manual default.
- Limits from `manual-api-values.pdf` (Proteox System Manual MAN-NS-0002 rev H):
  - Encoded in `backend/fridge_gateway/limits.py` with a page citation per channel. Documented in `docs/LIMITS.md`.
  - The gateway adds `status` to every reading. `GET /api/limits` returns the table.
  - Pressure-switch `pressure_state` alarms are now decoded (manual p.408).
- Accent colours appear on:
  - Temperature dots and markers, with the optimal band shaded on the log track.
  - Pressure tiles (left bar, sparkline, value).
  - 3D pins and the header.
- Scripts: `backend/scripts/windows/*.cmd` and `backend/scripts/linux/*.sh` (install, start, test, check, firewall, service at boot, hosts-add, Pi kiosk). `.gitattributes` keeps sh files LF and cmd files CRLF.
- Docs: `docs/TESTING.md`, `docs/DEPLOY.md` (with when to update hosts), `docs/LIMITS.md`.
- 26 tests pass. `test.cmd` was run end to end. The UI was checked in headless Edge with live data.

**Open / not verified**
- The Linux scripts were written but not executed (no bash on SD2). Run `test.sh` on the first Linux or Pi box.
- The Pi (`10.22.197.212`) cannot be reached from SD2. Confirm from the gateway PC.
- Derived limits need tuning to the factory test results (still power, PTR temperatures).
- 3CL-CP-01 service shows alarm: −3001 h against the existing 8000 h Grafana schedule.

**Next**
- Dashboard 2 (`builds/fridge-monitor/`): the desktop dashboard plus the Pi Neo/Plain kiosk on the same `/api/live` and `/api/history`, with the same limit colours.

## 2026-12-20 (2): direct DECS, deployment roles, settings check
- SD2 keeps the existing dashboard. The second PC runs the gateway with `decsDirect.mode: primary`. The live DECS probe read 72 of 72 values and the SD2 bridge was unaffected. The `control` block (Remote/Local) comes from session-manager getters. `/api/config/check` was added, and the conda env `fridge-gateway` created.

## 2026-12-20 (1): API mapping and shared backend
- Mapped the UI channels to 8088/8090 and DECS URIs (`docs/API-MAPPING.md`). Built `backend/` (GET-only, unified snapshot, history, health, locked settings, logging from 30 s to 24 h).
