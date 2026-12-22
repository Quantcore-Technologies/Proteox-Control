# Operating limits and status colours

The defaults come from **manual-api-values.pdf**, which is the Proteox System Manual MAN-NS-0002 rev H (436 pages). They are defined in [backend/fridge_gateway/limits.py](../backend/fridge_gateway/limits.py), and this table is generated from that file. You can change any limit, the profile or the colours in the dashboard under **Settings → Operating limits** (settings login required). Changes are stored as `limits.overrides` in `config/gateway.json`, and ↺ restores the manual default.

## How a reading is coloured

| Status | Condition | Default colour |
|---|---|---|
| ok | inside **optimal** | `#60A917` green |
| warn | outside optimal but inside the **alarm** limits | `#E3C800` yellow |
| alarm | outside the alarm limits | `#E51400` red |
| range | outside the sensor's calibrated range (manual Appendix A) | `#8A99A6` grey |

Each channel also has a **better** direction (the `Better` column below, editable in Settings → Operating limits):

- **low**: lower is better. Values under the optimal band still count as ok. Cryostat stages, PTR stages, vacuum gauges, pump exhaust lines and compressor return temperatures use this.
- **high**: higher is better (hours to pump service).
- **band**: stay inside the optimal band (still, sorb, tank, PG-03 tank line, heaters, compressor pressures, water in).

The gateway also sends a `grade` with each reading. It runs from 0 (best) to 1 (at the alarm limit). The UI uses it to shade colours: green, then yellow-green near the edge of the optimal band, then yellow, then red. So a 2.6 K PT2 plate is a deeper green than a 4.4 K one.

Pressure tiles and pump buttons fill according to the `fill` mode:

- **vacuum-log** (OVC-PG-01, 3CL-PG-02): log scale from atmosphere (empty) to 10 mPa (full). For example, OVC at 40 mPa is about 91 %.
- **vacuum** (3CL-PG-04/05/06): linear fraction of atmosphere pumped away.
- **level** (the others): reading ÷ alarm maximum.

There are two profiles:

- **cold**: the dilution unit is cold or circulating.
- **warm**: room temperature, vented or pumping.

`auto` uses cold while DRI-MIX-S is below 1 K.

Where the colours appear in Proteox Control:

- The temperature row dot and marker, with the optimal band shaded on the log track.
- A coloured left bar and sparkline on each pressure tile.
- The value colour when a reading is not ok.
- 3D pins (OVC, GT-01, PG-06, plates).
- The header health count.

## What the manual states, and what was derived

The manual gives these firm values:

- **Sensor ranges:** PT100 11–300 K, Cernox 1.2–300 K, RuOx MIX 0.5 mK–45 K, STL and SRB 30 mK–190 K, CLD 30 mK–150 K.
- **PTR stages:** about 50 K and about 4 K, with pre-circulation needing PT2 below 4.5 K.
- **State machine:** OVC < 1.0 Pa, MIX < 6 K, SRB < 6 K, GT-01 < 1500 Pa, bypass at 70.00 / 70.75 kPa, still power 25 mW, collect-mix ends at > 87 kPa.
- **Maximum working pressures:** GT-01 85 kPa, 3SP-VP-01 200 kPa.
- **Pressure-switch interlocks:** PS-02 at 21 kPa gauge (FP-01), PS-03 at 207 kPa gauge (CP-01).
- **Other figures:** 3CL-PG-03 100–800 Pa, and intended base temperature below 10 mK.

The chilled-water limit is not in the manual; it defers to the HiPace 400 and PTR compressor manuals. The existing SD2 alarm rule (> 13 °C for 60 s) is used instead.

Rows marked **derived** are margins around one of those figures, or around the live operating point on 20 December 2026. Tune them to your factory test results; the manual points to these for the optimal still power, for example.

The DRI-MIX-S optimal limit is ≤ 30 mK so that the current 24.9 mK base shows green. The manual's design target is below 10 mK; tighten the limit to 0.010 to flag anything above that.

The pressure switches also report a `pressure_state` field (0 = normal, 1 = alarm; manual p.408). The gateway exposes it as `switches.PS-0x.pressure`.

## Default table

| Channel | Unit | Better | Sensor range | Cold: optimal | Cold: alarm outside | Warm: optimal | Warm: alarm outside | Basis | Source |
|---|---|---|---|---|---|---|---|---|---|
| PTR1-PT1-S | K | low | −∞ … ∞ | 30 … 60 | −∞ … 80 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H 3.1 p.32: PTR 1st stage ~50 K, 2nd stage ~4 K |
| PTR1-PT2-S | K | low | −∞ … ∞ | 2.5 … 4.5 | −∞ … 6 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H 3.1 p.32: PTR 1st stage ~50 K, 2nd stage ~4 K; MAN-NS-0002 rev H 8.2.10.2 p.260: pre-circulation needs PTR stage 2 < 4.5 K |
| DRI-PT1-S | K | low | 11 … 300 | 30 … 65 | −∞ … 90 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.341: DRI-PT1-S PT100, range 11-300 K; MAN-NS-0002 rev H 3.1 p.32: PTR 1st stage ~50 K, 2nd stage ~4 K |
| DRI-PT2-S | K | low | 1.2 … 300 | 2.5 … 4.5 | −∞ … 6 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.342: DRI-PT2-S Cernox, range 1.2-300 K; MAN-NS-0002 rev H 8.2.10.2 p.260: pre-circulation needs PTR stage 2 < 4.5 K |
| DRI-STL-S | K | band | 0.03 … 190 | 0.5 … 1.2 | −∞ … 2.0 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.342: DRI-STL-S RuOx, range 0.030-190 K |
| DRI-CLD-S | K | low | 0.03 … 150 | 0.03 … 0.25 | −∞ … 0.5 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.342: DRI-CLD-S RuOx, range 0.030-150 K |
| DRI-MIX-S | K | low | 0.0005 … 45 | 0.007 … 0.03 | −∞ … 1.5 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.342: DRI-MIX-S01 RuOx (10 mK calibrated), range 0.0005-45 K; MAN-NS-0002 rev H p.37: intended use, mixing chamber plate below 10 mK; lowest seen on this fridge ~7 mK (user); MAN-NS-0002 rev H 8.1.2.4 p.184: DRI-MIX-S01 > 1.5 K needs manual control |
| SRB-GGS-S | K | band | 0.03 … 190 | −∞ … 6 | −∞ … 10 | −∞ … ∞ | −∞ … 320 | derived | MAN-NS-0002 rev H App. A p.343: SRB-GGS-S RuOx, range 0.030-190 K; MAN-NS-0002 rev H 8.1.2.1 p.178: GGHS on->off DRI-MIX-S01 < 6 K; GGHS off->condensing SRB-GGS-S < 6 K |
| OVC-PG-01 | Pa | low | −∞ … ∞ | −∞ … 0.1 | −∞ … 1.0 | −∞ … ∞ | −∞ … ∞ | derived | MAN-NS-0002 rev H 8.1.2.1 p.177: pump down->precool OVC-PG-01 < 1.0 Pa |
| 3CL-PG-01 | Pa | band | −∞ … ∞ | −∞ … 1500 | −∞ … 85000 | −∞ … 85000 | −∞ … 87000 | manual / existing rule | MAN-NS-0002 rev H Table 66 p.369: 3CL-GT-01 max working pressure 85 kPa; 8.1.2.3 p.183: condensing->circulating 3CL-PG-01 < 1500 Pa; collect mix ends > 87 kPa |
| 3CL-PG-02 | Pa | low | −∞ … ∞ | −∞ … 10 | −∞ … 100 | −∞ … ∞ | −∞ … ∞ | derived | MAN-NS-0002 rev H 11.5.1 p.303: turbo started once 3CL-PG-02 is ~100 Pa |
| 3CL-PG-03 | Pa | band | −∞ … ∞ | 100 … 800 | −∞ … 1500 | −∞ … ∞ | −∞ … ∞ | derived | MAN-NS-0002 rev H 11.4.1 p.285: 3CL-PG-03 in the 100-800 Pa range |
| 3CL-PG-04 | Pa | low | −∞ … ∞ | −∞ … 70000 | −∞ … 110000 | −∞ … 110000 | −∞ … 120000 | derived | MAN-NS-0002 rev H Table 26 p.184: bypass on < 70.00 kPa (PG-04 and PG-05), off > 70.75 kPa; MAN-NS-0002 rev H Table 2 p.29: 3CL-PS-02 interlock for 3CL-FP-01 at 21 kPa gauge |
| 3CL-PG-05 | Pa | low | −∞ … ∞ | −∞ … 70000 | −∞ … 280000 | −∞ … 280000 | −∞ … 300000 | derived | MAN-NS-0002 rev H Table 26 p.184: bypass on < 70.00 kPa (PG-04 and PG-05), off > 70.75 kPa; MAN-NS-0002 rev H Table 2 p.29: 3CL-PS-03 interlock for 3CL-CP-01 at 207 kPa gauge |
| 3CL-PG-06 | Pa | low | −∞ … ∞ | −∞ … 70000 | −∞ … 85000 | −∞ … ∞ | −∞ … ∞ | derived | MAN-NS-0002 rev H 8.2.7 p.216 / Table 54 p.328: rising 3CL-PG-04/05/06 while circulating = developing blockage |
| 3SP-PG-01 | Pa | band | −∞ … ∞ | −∞ … 150000 | −∞ … 200000 | −∞ … 150000 | −∞ … 200000 | derived | MAN-NS-0002 rev H Table 66 p.369: 3SP-VP-01 max working pressure 200 kPa |
| DRI-STL-H | W | band | 0 … ∞ | 0 … 0.025 | −∞ … 0.05 | 0 … 0.001 | −∞ … 0.025 | derived | MAN-NS-0002 rev H Table 26 p.184: still power > 25 mW switches compressor bypass off; 8.2.11 p.261: optimum from factory test |
| DRI-MIX-H | W | band | 0 … ∞ | 0 … 0.001 | −∞ … 0.01 | 0 … 0.001 | −∞ … 0.01 | derived | MAN-NS-0002 rev H 8.2.11 p.261 (heater off at base) |
| SRB-GGS-H | W | band | 0 … ∞ | 0 … 0.0001 | −∞ … ∞ | −∞ … ∞ | −∞ … ∞ | derived | MAN-NS-0002 rev H cooldown: sorb heater only during pre-cool (setpoint 20 K) |
| CP-01:service | h | high | −∞ … ∞ | 500 … ∞ | 0 … ∞ | 500 … ∞ | 0 … ∞ | manual / existing rule | Existing Grafana service schedule (config/pumps.json): CP 8000 h, FP 22000 h |
| FP-01:service | h | high | −∞ … ∞ | 500 … ∞ | 0 … ∞ | 500 … ∞ | 0 … ∞ | manual / existing rule | Existing Grafana service schedule (config/pumps.json): CP 8000 h, FP 22000 h |
| PTR-01:water-in | degC | band | −∞ … ∞ | 5 … 20 | 4 … 25 | 5 … 25 | 4 … 28 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:water-out | degC | low | −∞ … ∞ | −∞ … 38 | −∞ … 45 | −∞ … 38 | −∞ … 45 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:water-out2 | degC | low | −∞ … ∞ | −∞ … 38 | −∞ … 45 | −∞ … 38 | −∞ … 45 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:helium | degC | low | −∞ … ∞ | −∞ … 70 | −∞ … 85 | −∞ … 70 | −∞ … 85 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:helium-cooler | degC | low | −∞ … ∞ | −∞ … 30 | −∞ … 40 | −∞ … 30 | −∞ … 40 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:helium-cooler2 | degC | low | −∞ … ∞ | −∞ … 30 | −∞ … 40 | −∞ … 30 | −∞ … 40 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:p-high | Pa | band | −∞ … ∞ | 1900000.0 … 2400000.0 | 1500000.0 … 2600000.0 | −∞ … ∞ | −∞ … 2600000.0 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| PTR-01:p-low | Pa | band | −∞ … ∞ | 350000.0 … 600000.0 | 250000.0 … 800000.0 | −∞ … ∞ | −∞ … 2600000.0 | PROVISIONAL | PROVISIONAL - MAN-NS-0002 rev H pp.381-384 list the PTR compressor getters only; limits must come from the SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point (water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa) |
| CW-IN | degC | low | −∞ … ∞ | −∞ … 12.5 | −∞ … 13.0 | −∞ … 12.5 | −∞ … 13.0 | manual / existing rule | Existing SD2 alarm rule (alerts/CHILLED-WATER.md): > 13 degC for 60 s, recover <= 12.5 degC; MAN-NS-0002 rev H p.370 defers flow/inlet temperature to the HiPace 400 and PTR compressor manuals |
| CW-IN-RAW | degC | low | −∞ … ∞ | −∞ … 12.5 | −∞ … 13.0 | −∞ … 12.5 | −∞ … 13.0 | manual / existing rule | Existing SD2 alarm rule (alerts/CHILLED-WATER.md): > 13 degC for 60 s, recover <= 12.5 degC; MAN-NS-0002 rev H p.370 defers flow/inlet temperature to the HiPace 400 and PTR compressor manuals |
