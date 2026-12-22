"""DECS endpoint catalogue (getters only) and the user-selectable "extra data" for the views.

decs_catalog.json is generated from the manual's Components API tables by
tools/build_decs_catalog.py; it contains only type E (getter) and H (hybrid, read when called
without parameters) URIs. Setters are never included, and this service never passes parameters.
"""
import json
import math
import re
from pathlib import Path

from . import mapping as M

GROUPS = {"proteox": "Gas handling / Proteox", "temperature_control": "Temperature control",
          "flow_control": "Flow", "magnetic_field_control": "Magnet", "ups": "UPS", "sessionmanager": "Session"}
UNITS = {"OiTemperatureRecord": "K", "OiPressureRecord": "Pa", "OiCurrentRecord": "A", "OiVoltageRecord": "V",
         "OiPowerRecord": "W", "OiHeaterPowerRecord": "W", "OiResistanceRecord": "Ohm", "OiCountRecord": "",
         "OiControlLoopRecord": "K", "OiPumpSpeedRecord": "", "OiMolarFlowRecord": "mol/s"}
PANELS = ("temperatures", "pressures", "cooler", "fridge", "none")
ANCHORS_3D = ("none", "ptr", "cmp", "ovc", "tp", "ghs", "fp", "gt", "pg06", "nt", "sorb",
              "plate:DRI-PT1-S", "plate:DRI-PT2-S", "plate:DRI-STL-S", "plate:DRI-CLD-S", "plate:DRI-MIX-S")
MAX_EXTRA = 40


def _load():
    data = json.loads((Path(__file__).with_name("decs_catalog.json")).read_text(encoding="utf-8"))
    out = {}
    for e in data["entries"]:
        seg = e["uri"].split(".")
        out[e["uri"]] = {"uri": e["uri"], "types": e["types"], "record": e["record"],
                         "group": GROUPS.get(seg[2], seg[2]), "component": ".".join(seg[3:-1]) or seg[2],
                         "quantity": seg[-1], "unit": UNITS.get(e["record"], "")}
    # Allowlisted URIs used by the built-in panels are readable too (not all are in the tables).
    for uri in M.readable_uris():
        if uri not in out:
            seg = uri.split(".")
            out[uri] = {"uri": uri, "types": ["E"], "record": None, "group": GROUPS.get(seg[2], seg[2]),
                        "component": ".".join(seg[3:-1]) or seg[2], "quantity": seg[-1], "unit": ""}
    return out


CATALOG = _load()
READABLE = frozenset(CATALOG)
BUILTIN = M.readable_uris()

DEFAULT_VIEWS = {"hidden": [], "extra": [
    {"uri": M.THERMAL + "DRI_MIX_CL.setpoint", "label": "MXC loop setpoint", "panel": "temperatures", "pin3d": "none"},
    {"uri": M.THERMAL + "SRB_GGS_CL.setpoint", "label": "Sorb loop setpoint", "panel": "temperatures", "pin3d": "none"},
    {"uri": M.PTR_BASE + ".helium.temperature", "label": "PTR He", "panel": "none", "pin3d": "cmp"},
    {"uri": M.PTR_BASE + ".inlet_water.temperature", "label": "PTR water in", "panel": "none", "pin3d": "cmp"},
]}


def search(q="", limit=50):
    words = [w for w in re.split(r"\s+", (q or "").lower()) if w]
    rows = [e for e in CATALOG.values() if all(w in (e["uri"] + " " + e["group"]).lower() for w in words)]
    rows.sort(key=lambda e: (e["group"], e["uri"]))
    builtin = M.readable_uris()
    return [dict(e, builtin=e["uri"] in builtin) for e in rows[:max(1, min(300, limit))]]


def validate_views(value):
    """{"extra": [...added DECS values...], "hidden": [...built-in channel ids not shown in their panel...]}"""
    if not isinstance(value, dict) or set(value) - {"extra", "hidden"}:
        raise ValueError("views must be {\"extra\": [...], \"hidden\": [...]}")
    hidden = value.get("hidden", [])
    if not isinstance(hidden, list) or len(hidden) > 200 or any(h not in M.CHANNELS for h in hidden):
        raise ValueError("views.hidden must list built-in channel ids")
    extra = value.get("extra", [])
    if not isinstance(extra, list) or len(extra) > MAX_EXTRA:
        raise ValueError("views.extra must be a list of at most %d items" % MAX_EXTRA)
    out, seen = [], set()
    for x in extra:
        if not isinstance(x, dict) or x.get("uri") not in READABLE:
            raise ValueError("views.extra: unknown or non-readable DECS URI %r" % (x or {}).get("uri"))
        key = (x["uri"], x.get("panel"), x.get("pin3d"))
        if key in seen:
            continue
        seen.add(key)
        label = str(x.get("label") or CATALOG[x["uri"]]["component"] + " " + CATALOG[x["uri"]]["quantity"])[:40]
        panel = x.get("panel", "fridge")
        pin = x.get("pin3d", "none") or "none"
        if panel not in PANELS:
            raise ValueError("panel must be one of %s" % ", ".join(PANELS))
        if pin not in ANCHORS_3D:
            raise ValueError("pin3d must be one of %s" % ", ".join(ANCHORS_3D))
        out.append({"uri": x["uri"], "label": label, "panel": panel, "pin3d": pin})
    return {"extra": out, "hidden": sorted(set(hidden))}


def _num(v):
    return type(v) in (int, float) and math.isfinite(v)


def decode(uri, rec):
    """Generic read-only decoding of any DECS record -> (value, display, unit, valid)."""
    meta = CATALOG.get(uri, {})
    unit = meta.get("unit", "")
    if not isinstance(rec, (list, tuple)) or not rec:
        return None, "—", unit, None
    t = rec[0] if type(rec[0]) is int else None
    if uri.endswith(".rag_status") or meta.get("record") == "OiCumulativeStatus":
        sev = {0: "Normal", 50: "Warning", 100: "Error"}.get(rec[0], "Status %s" % rec[0])
        return rec[0], sev, "", True
    if t in (1000, 1030, 1120) and len(rec) >= 6:
        if rec[5] is not True:
            return None, "Unavailable", "", False
        names = {1030: ("Off", "On"), 1120: ("Closed", "Open")}.get(t, ("Closed", "Open"))
        v = rec[4]
        return v, names[1] if v == 1 else names[0] if v == 0 else "%.0f %%" % (v * 100), "", True
    if t == 1050 and len(rec) >= 5 and _num(rec[4]):   # control loop setpoint
        return rec[4], "off" if rec[4] == 0 else _fmt(rec[4], "K"), "K", True
    if t == 1200 and len(rec) >= 5:
        return rec[4], str(rec[4]), "", rec[5] if len(rec) > 5 and type(rec[5]) is bool else None
    if len(rec) >= 6 and _num(rec[4]) and type(rec[5]) is bool:
        u = {0: "K", 10: "Pa", 1040: "W"}.get(t, unit)
        if u == "K" and uri.startswith("oi.decs.proteox.") and rec[5]:   # equipment (pumps, compressor): degC
            c = rec[4] - 273.15
            return round(c, 2), "%.1f degC" % c, "degC", True
        return (rec[4], _fmt(rec[4], u), u, True) if rec[5] else (None, "Invalid", u, False)
    if isinstance(rec[0], str):
        return rec[0], rec[0] or "—", "", True
    nums = [x for x in rec[4:] if _num(x)] if t is not None else [x for x in rec if _num(x)]
    if nums and unit == "K" and uri.startswith("oi.decs.proteox."):   # equipment temperature without a validity flag
        c = nums[0] - 273.15
        return round(c, 2), "%.1f degC" % c, "degC", None
    return (nums[0], _fmt(nums[0], unit), unit, None) if nums else (None, "—", unit, None)


def _fmt(v, unit):
    a = abs(v)
    if unit == "K":
        return "%.1f mK" % (v * 1e3) if 0 < a < 1 else "%.3f K" % v if a < 10 else "%.2f K" % v
    if unit == "Pa":
        return "%.2f kPa" % (v / 1e3) if a >= 1000 else "%.2f Pa" % v if a >= 0.1 or a == 0 else "%.1e Pa" % v
    if unit == "W":
        return "%.2f mW" % (v * 1e3) if 0 < a < 1 else "%.2f W" % v
    return ("%.4g" % v) + (" " + unit if unit else "")


def extra_snapshot(records, views, now, stale_ms):
    out = []
    for x in (views or {}).get("extra", []):
        item = records.get(x["uri"])
        base = dict(x, unit=CATALOG.get(x["uri"], {}).get("unit", ""))
        if not isinstance(item, dict) or item.get("error") or item.get("record") is None:
            base.update(value=None, display="—", valid=None, available=False,
                        note="not read yet - needs the direct DECS session (decsDirect.mode primary/always)"
                        if not isinstance(item, dict) else (item.get("error") or "unavailable"))
        else:
            v, disp, unit, valid = decode(x["uri"], item["record"])
            rx = item.get("receivedAt")
            base.update(value=v, display=disp, unit=unit, valid=valid, available=True, receivedAt=rx,
                        stale=rx is None or now - rx > stale_ms)
        out.append(base)
    return out
