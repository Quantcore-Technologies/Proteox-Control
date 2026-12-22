"""Operating limits and status colours for every numeric channel.

Defaults come from the Proteox System Manual MAN-NS-0002 rev H (manual-api-values.pdf). Each
entry cites its source; values marked "derived" are engineering margins chosen around a manual
figure or the live 2026-12-20 operating point and are meant to be tuned in Settings.

Model per channel and profile:
    optimal [lo, hi]  inside            -> "ok"
    alarm   [lo, hi]  inside, not optimal -> "warn"
                      outside           -> "alarm"
    sensorRange [lo, hi] outside        -> "range" (reading outside the sensor's calibrated range)
``None`` means unbounded on that side.

Profiles: "cold" (dilution unit cold / circulating) and "warm" (room temperature, vented or
pumping). "auto" picks cold while DRI-MIX-S is below ``autoColdBelowK``.
"""
import copy
import math
import re

from .mapping import CHANNELS

M = "MAN-NS-0002 rev H"
SRC = {
    "pt100": M + " App. A p.341: DRI-PT1-S PT100, range 11-300 K",
    "cernox": M + " App. A p.342: DRI-PT2-S Cernox, range 1.2-300 K",
    "ruox_stl": M + " App. A p.342: DRI-STL-S RuOx, range 0.030-190 K",
    "ruox_mix": M + " App. A p.342: DRI-MIX-S01 RuOx (10 mK calibrated), range 0.0005-45 K",
    "ruox_cld": M + " App. A p.342: DRI-CLD-S RuOx, range 0.030-150 K",
    "ruox_srb": M + " App. A p.343: SRB-GGS-S RuOx, range 0.030-190 K",
    "ptr": M + " 3.1 p.32: PTR 1st stage ~50 K, 2nd stage ~4 K",
    "precirc": M + " 8.2.10.2 p.260: pre-circulation needs PTR stage 2 < 4.5 K",
    "intended": M + " p.37: intended use, mixing chamber plate below 10 mK; lowest seen on this fridge ~7 mK (user)",
    "hightemp": M + " 8.1.2.4 p.184: DRI-MIX-S01 > 1.5 K needs manual control",
    "gghs": M + " 8.1.2.1 p.178: GGHS on->off DRI-MIX-S01 < 6 K; GGHS off->condensing SRB-GGS-S < 6 K",
    "ovc": M + " 8.1.2.1 p.177: pump down->precool OVC-PG-01 < 1.0 Pa",
    "gt01": M + " Table 66 p.369: 3CL-GT-01 max working pressure 85 kPa; 8.1.2.3 p.183: condensing->circulating 3CL-PG-01 < 1500 Pa; collect mix ends > 87 kPa; site: GT-01 full at about 84 kPa on this fridge (user)",
    "pg03": M + " 11.4.1 p.285: 3CL-PG-03 in the 100-800 Pa range",
    "pg02": M + " 11.5.1 p.303: turbo started once 3CL-PG-02 is ~100 Pa",
    "bypass": M + " Table 26 p.184: bypass on < 70.00 kPa (PG-04 and PG-05), off > 70.75 kPa",
    "ps02": M + " Table 2 p.29: 3CL-PS-02 interlock for 3CL-FP-01 at 21 kPa gauge",
    "ps03": M + " Table 2 p.29: 3CL-PS-03 interlock for 3CL-CP-01 at 207 kPa gauge",
    "blocking": M + " 8.2.7 p.216 / Table 54 p.328: rising 3CL-PG-04/05/06 while circulating = developing blockage",
    "3sp": M + " Table 66 p.369: 3SP-VP-01 max working pressure 200 kPa",
    "still": M + " Table 26 p.184: still power > 25 mW switches compressor bypass off; 8.2.11 p.261: optimum from factory test",
    "sorb": M + " cooldown: sorb heater only during pre-cool (setpoint 20 K)",
    "water": "Existing SD2 alarm rule (alerts/CHILLED-WATER.md): > 13 degC for 60 s, recover <= 12.5 degC; "
             + M + " p.370 defers flow/inlet temperature to the HiPace 400 and PTR compressor manuals",
    "service": "Existing Grafana service schedule (config/pumps.json): CP 8000 h, FP 22000 h",
    "ptrc": "PROVISIONAL - " + M + " pp.381-384 list the PTR compressor getters only; limits must come from the "
            "SHI F-100 compressor manual (not provided). Set around the 2026-12-20 operating point "
            "(water in 11 degC, out 31-32 degC, helium 55 degC, high 2.19 MPa, low 0.47 MPa)",
}


def L(sensor, cold_opt, cold_alarm, warm_opt, warm_alarm, source, derived=True):
    return {"sensorRange": list(sensor), "source": source, "derived": derived,
            "profiles": {"cold": {"optimal": list(cold_opt), "alarm": list(cold_alarm)},
                         "warm": {"optimal": list(warm_opt), "alarm": list(warm_alarm)}}}


N = None
DEFAULT_LIMITS = {
    # temperatures (K)
    "PTR1-PT1-S": L((N, N), (30, 60), (N, 80), (N, N), (N, 320), SRC["ptr"]),
    "PTR1-PT2-S": L((N, N), (2.5, 4.5), (N, 6), (N, N), (N, 320), SRC["ptr"] + "; " + SRC["precirc"]),
    "DRI-PT1-S": L((11, 300), (30, 65), (N, 90), (N, N), (N, 320), SRC["pt100"] + "; " + SRC["ptr"]),
    "DRI-PT2-S": L((1.2, 300), (2.5, 4.5), (N, 6), (N, N), (N, 320), SRC["cernox"] + "; " + SRC["precirc"]),
    "DRI-STL-S": L((0.03, 190), (0.5, 1.2), (N, 2.0), (N, N), (N, 320), SRC["ruox_stl"]),
    "DRI-CLD-S": L((0.03, 150), (0.03, 0.25), (N, 0.5), (N, N), (N, 320), SRC["ruox_cld"]),
    "DRI-MIX-S": L((0.0005, 45), (0.007, 0.030), (N, 1.5), (N, N), (N, 320),
                   SRC["ruox_mix"] + "; " + SRC["intended"] + "; " + SRC["hightemp"]),
    "SRB-GGS-S": L((0.03, 190), (N, 6), (N, 10), (N, N), (N, 320), SRC["ruox_srb"] + "; " + SRC["gghs"]),
    # pressures (Pa, absolute)
    "OVC-PG-01": L((N, N), (N, 0.1), (N, 1.0), (N, N), (N, N), SRC["ovc"]),
    "3CL-PG-01": L((N, N), (N, 1500), (N, 85000), (N, 84000), (N, 87000), SRC["gt01"], derived=False),
    "3CL-PG-02": L((N, N), (N, 10), (N, 100), (N, N), (N, N), SRC["pg02"]),
    "3CL-PG-03": L((N, N), (100, 800), (N, 1500), (N, N), (N, N), SRC["pg03"]),
    "3CL-PG-04": L((N, N), (N, 70000), (N, 110000), (N, 110000), (N, 120000), SRC["bypass"] + "; " + SRC["ps02"]),
    "3CL-PG-05": L((N, N), (N, 70000), (N, 280000), (N, 280000), (N, 300000), SRC["bypass"] + "; " + SRC["ps03"]),
    "3CL-PG-06": L((N, N), (N, 70000), (N, 85000), (N, N), (N, N), SRC["blocking"]),
    "3SP-PG-01": L((N, N), (N, 150000), (N, 200000), (N, 150000), (N, 200000), SRC["3sp"]),
    # heaters (W)
    "DRI-STL-H": L((0, N), (0, 0.025), (N, 0.05), (0, 0.001), (N, 0.025), SRC["still"]),
    "DRI-MIX-H": L((0, N), (0, 0.001), (N, 0.01), (0, 0.001), (N, 0.01), M + " 8.2.11 p.261 (heater off at base)"),
    "SRB-GGS-H": L((0, N), (0, 0.0001), (N, N), (N, N), (N, N), SRC["sorb"]),
    # pump time to service (h); negative = overdue
    "CP-01:service": L((N, N), (500, N), (0, N), (500, N), (0, N), SRC["service"], derived=False),
    "FP-01:service": L((N, N), (500, N), (0, N), (500, N), (0, N), SRC["service"], derived=False),
    # PTR compressor (SHI F-100 on this system; degC / Pa). PROVISIONAL: the Proteox manual only
    # lists these endpoints (pp.381-384); limits belong to the compressor manual, which was not
    # provided. Bands are set around the 2026-12-20 operating point - confirm and edit in Settings.
    "PTR-01:water-in": L((N, N), (5, 20), (4, 25), (5, 25), (4, 28), SRC["ptrc"]),
    "PTR-01:water-out": L((N, N), (N, 38), (N, 45), (N, 38), (N, 45), SRC["ptrc"]),
    "PTR-01:water-out2": L((N, N), (N, 38), (N, 45), (N, 38), (N, 45), SRC["ptrc"]),
    "PTR-01:helium": L((N, N), (N, 70), (N, 85), (N, 70), (N, 85), SRC["ptrc"]),
    "PTR-01:helium-cooler": L((N, N), (N, 30), (N, 40), (N, 30), (N, 40), SRC["ptrc"]),
    "PTR-01:helium-cooler2": L((N, N), (N, 30), (N, 40), (N, 30), (N, 40), SRC["ptrc"]),
    "PTR-01:p-high": L((N, N), (1.9e6, 2.4e6), (1.5e6, 2.6e6), (N, N), (N, 2.6e6), SRC["ptrc"]),
    "PTR-01:p-low": L((N, N), (0.35e6, 0.6e6), (0.25e6, 0.8e6), (N, N), (N, 2.6e6), SRC["ptrc"]),
    # chilled water (degC)
    "CW-IN": L((N, N), (N, 12.5), (N, 13.0), (N, 12.5), (N, 13.0), SRC["water"], derived=False),
    "CW-IN-RAW": L((N, N), (N, 12.5), (N, 13.0), (N, 12.5), (N, 13.0), SRC["water"], derived=False),
}

# Which direction is good. "low": lower is better (cryostat stages, vacuum gauges, pump exhaust,
# compressor return temperatures) - values under the optimal band are still "ok" and the colour
# gets greener as the value falls. "high": higher is better (hours to service). "band": stay inside
# the optimal band (still, sorb, tank, PG-03 still line, heaters, compressor pressures, water in).
LOW = ("PTR1-PT1-S", "PTR1-PT2-S", "DRI-PT1-S", "DRI-PT2-S", "DRI-CLD-S", "DRI-MIX-S",
       "OVC-PG-01", "3CL-PG-02", "3CL-PG-04", "3CL-PG-05", "3CL-PG-06",
       "PTR-01:water-out", "PTR-01:water-out2", "PTR-01:helium", "PTR-01:helium-cooler",
       "PTR-01:helium-cooler2", "CW-IN", "CW-IN-RAW")
HIGH = ("CP-01:service", "FP-01:service")
# How a pressure tile / pump button fills. "vacuum-log": log scale from atmosphere (empty) to
# ``floor`` Pa (full) - high-vacuum gauges, e.g. OVC at 40 mPa ~ 91 %. "vacuum": linear fraction of
# atmosphere pumped away (rough-vacuum lines). "level": value / alarm max (tank and the rest).
ATM_PA = 101325.0
FILL = {"OVC-PG-01": {"mode": "vacuum-log", "floor": 0.01},
        "3CL-PG-02": {"mode": "vacuum-log", "floor": 0.01},
        "3CL-PG-04": {"mode": "vacuum"}, "3CL-PG-05": {"mode": "vacuum"}, "3CL-PG-06": {"mode": "vacuum"}}
for _ch, _e in DEFAULT_LIMITS.items():
    _e["better"] = "low" if _ch in LOW else "high" if _ch in HIGH else "band"
    if _ch in FILL:
        _e["fill"] = dict(FILL[_ch])
    elif _ch.startswith(("3CL-PG", "3SP-PG", "OVC-PG")):
        _e["fill"] = {"mode": "level"}
BETTER = ("low", "high", "band")

DEFAULT_SETTINGS = {
    "profile": "auto",            # auto | cold | warm
    "autoColdBelowK": 1.0,        # auto: cold while DRI-MIX-S < this
    "colors": {"ok": "#60A917", "warn": "#E3C800", "alarm": "#E51400", "range": "#8A99A6"},
    "overrides": {},              # {channel: {"sensorRange": [lo,hi], "profiles": {cold|warm: {optimal, alarm}}}}
}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _pair(v, what):
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError("%s must be [min, max] (null = unbounded)" % what)
    out = []
    for x in v:
        if x is None:
            out.append(None)
        elif type(x) in (int, float) and math.isfinite(x):
            out.append(x)
        else:
            raise ValueError("%s values must be numbers or null" % what)
    if out[0] is not None and out[1] is not None and out[0] > out[1]:
        raise ValueError("%s min must be <= max" % what)
    return out


def validate_settings(value):
    """Validate the editable ``limits`` settings block; returns a clean copy."""
    if not isinstance(value, dict):
        raise ValueError("limits must be an object")
    out = copy.deepcopy(DEFAULT_SETTINGS)
    for key in value:
        if key not in DEFAULT_SETTINGS:
            raise ValueError("limits.%s is not editable" % key)
    if "profile" in value:
        if value["profile"] not in ("auto", "cold", "warm"):
            raise ValueError("limits.profile must be auto, cold or warm")
        out["profile"] = value["profile"]
    if "autoColdBelowK" in value:
        v = value["autoColdBelowK"]
        if type(v) not in (int, float) or not 0 < v < 300:
            raise ValueError("autoColdBelowK must be a number 0..300")
        out["autoColdBelowK"] = v
    if "colors" in value:
        if not isinstance(value["colors"], dict):
            raise ValueError("limits.colors must be an object")
        for k, c in value["colors"].items():
            if k not in out["colors"] or not isinstance(c, str) or not _HEX.match(c):
                raise ValueError("colors.%s must be #RRGGBB" % k)
            out["colors"][k] = c.upper()
    if "overrides" in value:
        ov = value["overrides"]
        if not isinstance(ov, dict):
            raise ValueError("limits.overrides must be an object")
        clean = {}
        for ch, spec in ov.items():
            if ch not in DEFAULT_LIMITS or not isinstance(spec, dict):
                raise ValueError("unknown limit channel %s" % ch)
            c = {}
            if "sensorRange" in spec:
                c["sensorRange"] = _pair(spec["sensorRange"], ch + ".sensorRange")
            if "better" in spec:
                if spec["better"] not in BETTER:
                    raise ValueError("%s.better must be low, high or band" % ch)
                c["better"] = spec["better"]
            for prof, bands in (spec.get("profiles") or {}).items():
                if prof not in ("cold", "warm") or not isinstance(bands, dict):
                    raise ValueError("%s: profiles are cold and warm" % ch)
                pb = {}
                for band in ("optimal", "alarm"):
                    if band in bands:
                        pb[band] = _pair(bands[band], "%s.%s.%s" % (ch, prof, band))
                c.setdefault("profiles", {})[prof] = pb
            clean[ch] = c
        out["overrides"] = clean
    return out


CODE_DEFAULTS = copy.deepcopy(DEFAULT_LIMITS)


def set_base(profile_limits):
    """Use a system profile's default ranges (config/systems/<fridge>.json "limitDefaults")."""
    DEFAULT_LIMITS.clear()
    DEFAULT_LIMITS.update(copy.deepcopy(CODE_DEFAULTS))
    for ch, e in (profile_limits or {}).items():
        if ch not in DEFAULT_LIMITS or not isinstance(e, dict):
            continue
        entry = DEFAULT_LIMITS[ch]
        if "sensorRange" in e:
            entry["sensorRange"] = _pair(e["sensorRange"], ch + ".sensorRange")
        for prof, bands in (e.get("profiles") or {}).items():
            if prof in ("cold", "warm") and isinstance(bands, dict):
                for band in ("optimal", "alarm"):
                    if band in bands:
                        entry["profiles"][prof][band] = _pair(bands[band], "%s.%s.%s" % (ch, prof, band))
        for k in ("source", "derived"):
            if k in e:
                entry[k] = e[k]
        if e.get("better") in BETTER:
            entry["better"] = e["better"]
        if isinstance(e.get("fill"), dict) and e["fill"].get("mode") in ("vacuum-log", "vacuum", "level"):
            entry["fill"] = dict(e["fill"])


def effective(settings):
    """Defaults merged with user overrides."""
    table = copy.deepcopy(DEFAULT_LIMITS)
    for ch, spec in (settings.get("overrides") or {}).items():
        if ch not in table:
            continue
        if "sensorRange" in spec:
            table[ch]["sensorRange"] = spec["sensorRange"]
        if spec.get("better") in BETTER:
            table[ch]["better"] = spec["better"]
        for prof, bands in (spec.get("profiles") or {}).items():
            table[ch]["profiles"][prof].update(bands)
        table[ch]["overridden"] = True
    for ch, entry in table.items():
        meta = CHANNELS.get(ch, {})
        entry.update(unit=meta.get("unit"), label=meta.get("label", ch))
    return table


def _inside(v, pair):
    lo, hi = pair
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def _bands(entry, profile):
    """Optimal / alarm bands with the 'good' side opened up for low/high-is-better channels."""
    b = entry["profiles"][profile]
    opt, al = list(b["optimal"]), list(b["alarm"])
    better = entry.get("better", "band")
    if better == "low":
        opt[0] = al[0] = None
    elif better == "high":
        opt[1] = al[1] = None
    return opt, al


def classify(value, entry, profile):
    if value is None or type(value) not in (int, float):
        return "unknown"
    if not _inside(value, entry["sensorRange"]):
        return "range"
    opt, al = _bands(entry, profile)
    if _inside(value, opt):
        return "ok"
    return "warn" if _inside(value, al) else "alarm"


def _pos(v, lo, hi):
    """0..1 position of v between lo and hi; log scale whenever all are positive (K, Pa span decades)."""
    if lo == hi:
        return 0.0 if v <= lo else 1.0
    if lo > 0 and hi > 0 and v > 0:
        t = (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
    else:
        t = (v - lo) / (hi - lo)
    return min(1.0, max(0.0, t))


OK_SPAN = 0.35   # grade 0..0.35 = inside optimal, 0.35..1 = towards the alarm limit


def grade(value, entry, profile):
    """0 (best) .. 1 (at/after the alarm limit) for colour shading; None if not numeric."""
    if value is None or type(value) not in (int, float):
        return None
    b = entry["profiles"][profile]
    (olo, ohi), (alo, ahi) = b["optimal"], b["alarm"]
    better = entry.get("better", "band")
    if better == "high":   # mirror: work on -value
        value, olo, ohi, alo, ahi = (-value, None if ohi is None else -ohi, None if olo is None else -olo,
                                     None if ahi is None else -ahi, None if alo is None else -alo)
        better = "low"
    if better == "low":
        if ohi is None:
            return 0.0
        if value <= ohi:
            base = olo if olo is not None and olo < ohi else (ohi / 100.0 if ohi > 0 else ohi - 1.0)
            return round(OK_SPAN * _pos(value, base, ohi), 3)
        if ahi is None or ahi <= ohi:
            return 0.5
        return round(OK_SPAN + (1 - OK_SPAN) * _pos(value, ohi, ahi), 3)
    # band: 0 inside the optimal band, rising towards whichever alarm edge is nearer
    if _inside(value, (olo, ohi)):
        return 0.0
    if ohi is not None and value > ohi:
        return 0.5 if ahi is None or ahi <= ohi else round(OK_SPAN + (1 - OK_SPAN) * _pos(value, ohi, ahi), 3)
    if olo is not None and value < olo:
        if alo is None or alo >= olo:
            return 0.5
        return round(OK_SPAN + (1 - OK_SPAN) * (1 - _pos(value, alo, olo)), 3)
    return 0.0


def active_profile(settings, snap):
    if settings["profile"] in ("cold", "warm"):
        return settings["profile"]
    mc = (snap.get("temperatures") or {}).get("DRI-MIX-S") or {}
    v = mc.get("value")
    return "cold" if isinstance(v, (int, float)) and v < settings["autoColdBelowK"] else "warm"


def annotate(snap, settings):
    """Add ``status`` to every numeric reading and a ``limits`` summary to the snapshot."""
    table = effective(settings)
    profile = active_profile(settings, snap)
    counts = {"ok": 0, "warn": 0, "alarm": 0, "range": 0, "unknown": 0}

    def mark(ch, reading, key="value"):
        entry = table.get(ch)
        if entry is None or reading is None:
            return
        st = classify(reading.get(key), entry, profile)
        reading["status"] = st
        if st in ("ok", "warn", "alarm"):
            g = grade(reading.get(key), entry, profile)
            if g is not None:
                reading["grade"] = 1.0 if st == "alarm" else g
        counts[st] += 1

    for group in ("temperatures", "pressures", "heaters"):
        for ch, r in (snap.get(group) or {}).items():
            mark(ch, r)
    for pid, p in (snap.get("pumps") or {}).items():
        if pid + ":service" in table:
            p["serviceStatus"] = classify(p.get("serviceHours"), table[pid + ":service"], profile)
            counts[p["serviceStatus"]] += 1
    w = snap.get("water")
    if w:
        mark("CW-IN", w)
    for ch, r in (((snap.get("ptrCompressor") or {}).get("channels")) or {}).items():
        mark(ch, r)
    for sw in (snap.get("switches") or {}).values():
        if sw.get("alarm"):
            counts["alarm"] += 1
    snap["limits"] = {"profile": profile, "mode": settings["profile"], "colors": settings["colors"], "counts": counts}
    return snap
