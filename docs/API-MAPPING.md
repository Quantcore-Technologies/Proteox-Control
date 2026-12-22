# Proteox fridge API mapping

Checked against the live system on 20 December 2026 from SD2 (`Weides-lab-SD2`, campus 130.209.177.88, fridge LAN 192.168.1.241). Only GET requests and DECS getter calls were sent.

The gateway's own read-only DECS session was tested live: 72 of 72 getters were read, and valve, pump and switch states matched the dashboard. The SD2 bridge kept recording before, during and after (`recording`, 66 subscriptions, publications advancing).

## Data path

```text
Proteox hardware (Mercury/Lakeshore, gas-handling PLC)
   │
oi.DECS WAMP router  ws://192.168.1.254:8080/ws  realm "ucss"  (WAMP-CRA login)
   │   getter RPCs + topic subscriptions, read-only
Proteox-Bridge (mirror/readonly_visa_bridge.py, SD2)
   ├─ loopback VISA socket 127.0.0.1:33576 ── Proteox-Viewer collector (every 2 s)
   └─ 66 DECS topic subscriptions ─────────── data/schematic-state.json
   │
Proteox-Campus (Node, :8088)  /api/latest  /api/decs-status  /api/decs-steps  /api/history
Proteox-API   (Django, :8090) /api/v1/data  /api/v1/sensors  /healthz   (PostgreSQL, 6 h raw + 30 d 1-min)
   │
fridge-gateway (this repo, :8097, second PC)  ← primary: its own read-only DECS session to the router;
                                                 fallback: SD2 8088 + 8090 (history)
```

Chilled water: Raspberry Pi `10.22.197.212` (`GET /api/temperature` returns one record, e.g. `{"temperature_c":10.0,"timestamp":"2026-12-20T14:04:46.550333"}`, with a naive sensor-clock timestamp) → PC2 relay `weideslab-PC2:8089/v1/chilled-water` → 8088 `/api/latest`. SD2 **cannot** reach the Pi on port 80 or 5000. Only the relay and 8088 are reachable from SD2.

## Channel map

| UI ID (Proteox Control) | Meaning | 8088 / 8090 sensor | DECS URI (`oi.decs.…`) | Record |
|---|---|---|---|---|
| DRI-MIX-S | Mixing chamber | get_MC_T | temperature_control.DRI_MIX_CL.DRI_MIX_S.temperature | 0 |
| DRI-CLD-S | Cold plate | get_CP_T | temperature_control.DRI_CLD_S.temperature | 0 |
| DRI-STL-S | Still | get_STILL_T | temperature_control.DRI_STL_S.temperature | 0 |
| DRI-PT2-S | PT2 plate (PT2-DRI) | get_DR2_T | temperature_control.DRI_PT2_S.temperature | 0 |
| DRI-PT1-S | PT1 plate (PT1-DRI) | get_DR1_T | temperature_control.DRI_PT1_S.temperature | 0 |
| PTR1-PT2-S | PTR 2nd stage (PT2-PTR) | get_PT2_T1 | temperature_control.PTR1_PT2_S.temperature | 0 |
| PTR1-PT1-S | PTR 1st stage (PT1-PTR) | get_PT1_T1 | temperature_control.PTR1_PT1_S.temperature | 0 |
| SRB-GGS-S | Sorb / gas-gap switch | get_SRB_T | temperature_control.SRB_GGS_CL.SRB_GGS_S.temperature | 0 |
| 3CL-PG-01…06 | Mixture tank … cold trap | get_P1_P … get_P6_P | proteox.3CL_PG_0n.pressure | 10 |
| OVC-PG-01 | OVC | get_OVC_P | proteox.OVC_PG_01.pressure | 10 |
| 3SP-PG-01 | Service panel | — (decs-status only) | proteox.3SP_PG_01.pressure | 10 |
| DRI-MIX-H | MC heater W, setpoint | get_MC_H | temperature_control.DRI_MIX_CL.DRI_MIX_H.power, DRI_MIX_CL.setpoint | 1040, 1050 |
| DRI-STL-H | Still heater W | get_STILL_H | temperature_control.DRI_STL_H.power | 1040 |
| SRB-GGS-H | Sorb heater W, setpoint | — (decs-status only) | temperature_control.SRB_GGS_CL.SRB_GGS_H.power, SRB_GGS_CL.setpoint | 1040, 1050 |
| AV-01…08 | Automatic valves | decs-status | proteox.3CL_GHS.3CL_AV_0n.state / .rag_status | 1000 |
| OVC-AV-01 | OVC valve | decs-status | proteox.OVC_AV_01.state | 1000 |
| PS-02, PS-03 | Pressure switches | decs-status | proteox.3CL_GHS.3CL_PS_0n.state | 1120 |
| CP-01 / FP-01 | Compressor / forepump on-off | decs-status | proteox.3CL_CP_01.state / 3CL_FP_01.state | 1030 |
| TP-01 | Turbo | decs-status | proteox.3CL_TP.3CL_TP_01.state (+ group 3CL_TP.state) | 1030 |
| cooler (PTR1) | Pulse tube running/off | decs-status | proteox.3CL_PTR.3CL_PTR_01.state (+ group 3CL_PTR.state) | 1030 |
| pump runtime | Operating hours | get_CP01/FP01/TP01/PTR01_RUNTIME | proteox.…operating_hours.count | 1200 |
| service hours | 8000−CP, 22000−FP | CP01/FP01_SERVICE_HOURS | derived | — |
| control mode | Remote / Local, controlling user | — (DECS only) | sessionmanager.system_control_mode ([1] = remote), sessionmanager.system_controller ([flag, user]) | — |
| fridge state | Major / minor stage | decs-status | proteox.state (+ status_message, exit_condition, monitored_entity, rag_status, active_errors) | 5000 |
| CW-IN / CW-IN-RAW | Chilled-water intake °C | chilled_water_intake(_raw) | Pi / PC2 relay | — |
| MV-01…06, 3SP-MV-01/02 | Manual valves | — | none (no position sensor) | — |

Record layouts: `[type, ts_hi, ts_lo, ts_ns, value, valid, demand?, enabled?]`. The timestamp is `(hi·2³² + lo)` seconds plus `ns`. See `backend/fridge_gateway/decs_records.py`.

## Coverage

All values the Proteox Control UI uses are available from 8088 (`/api/latest` + `/api/decs-status`). The UI-only items without a source are listed here.

- **Manual valves (MV-xx)**: no position sensor, so the gateway reports them as `Unobservable`.
- **"Remote/Local" mode**: this is now read from the DECS session manager (`/api/live` → `control`). It is the DECS control mode. Access through the router is always remote. Local mode logs every remote session out (Proteox manual 5.3.3), so the feed goes stale and `control.mode` becomes `null`.
- **Magnet temperature (get_MAG_T)** and **³He flow (get_3He_F, retired as invalid)**: not used by this fridge's dashboard.

The fridge's own DECS stage was `IDLE` on 20 December 2026, but the plant was circulating: MC was 24.9 mK, AV-03 was open (bypass) and CP-01 was off. The UI must show the DECS stage as reported. It must not infer a stage.

## Read through the direct DECS session only

The SD2 dashboard does not record the values below. The gateway reads them through its own session (`decsDirect.mode` set to `primary` or `always`). All are getters ("E", called without parameters) per manual p.377. Values are from 20 December 2026.

| Data | DECS URI (`oi.decs.proteox.…`) | Live value |
|---|---|---|
| PTR compressor (SHI F-100): cooling water in / out / out 2 | `3CL_PTR.3CL_PTR_01.inlet_water` / `outlet_water` / `outlet2_water` `.temperature` | 11 / 31 / 32 °C (DECS reports K) |
| PTR compressor helium: discharge / cooler / cooler 2 | `3CL_PTR.3CL_PTR_01.helium` / `cooler_helium` / `cooler2_helium` `.temperature` | 55 / 14 / 16 °C |
| PTR compressor high / low side | `3CL_PTR.3CL_PTR_01.high_side.pressure` / `low_side.pressure` | 2.19 / 0.47 MPa |
| UPS (gas and control racks) | `AUX_UPS.state` (0 normal, 10 on battery, 20 critical) | 0, on mains |
| Control mode / controller | `oi.decs.sessionmanager.system_control_mode` / `system_controller` | Remote, nobody in control |
| Anything else from the manual's API tables | 239 getters in `backend/fridge_gateway/decs_catalog.json` | chosen in Settings → Data in views |

These channels are not provided on this fridge: Cryomech `oil.temperature`, `motor.current` and SHI `compresor2_helium.temperature` all return `wamp.error.invalid_uri`. The gateway skips them and retries every 10 minutes.

Chilled water has two sources:

- The Pi (`/api/temperature`) measures the facility loop.
- The PTR compressor's `inlet_water` sensor measures the compressor inlet.

Both are shown in the header and the cooler card.

## Known discrepancy

3CL-PG-01 (mixture tank, near 0 Pa while circulating) reads `11.16 Pa` from the getter (VISA `/api/latest` and the direct session). The value published on the topic (8088 `/api/decs-status`) is `-89.6 Pa`. Both are flagged valid.

Update 2026-12-20: the gateway's own getter call does not settle on one value. Over 30 s of sampling it returned `11.16 Pa` and then `-89.59 Pa`, both valid.

**Conflict rule (user decision):** the gateway's own DECS session wins any conflict. Setting `decsDirect.preferOwn: true` (the default) has these effects:

- In `failover` mode, the session reads every mapped channel even while the SD2 dashboard is up.
- A fresh, valid own reading replaces the dashboard's VISA value.

Settings → Endpoint mapping shows *own DECS session* in the "read via" column, plus *dashboard says …* when the two disagree by more than 5 %. Set `preferOwn: false` to go back to reading only what the dashboard lacks.

## Sources that must not be used

- **127.0.0.1:33576 (VISA socket)**: it accepts **one client at a time**, and the running collector uses it every 2 s. A second client would block live collection.
- **`decs_visa.py` upstream entry point**: it opens a controlling session. Use the observer pattern only.
