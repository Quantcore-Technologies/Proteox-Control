"""Decode oi.DECS WAMP records and build the unified fridge snapshot.

Record layouts follow the Proteox System Manual section 13.2 and match what the existing
observer bridge stores (verified against live records on 2026-12-20):

    temperature  [0,    hi, lo, ns, value, valid]
    pressure     [10,   hi, lo, ns, value, valid]
    heater power [1040, hi, lo, ns, power, valid, demand, enabled]
    valve state  [1000, hi, lo, ns, actual, valid, demand]
    pump state   [1030, hi, lo, ns, actual, valid, demand]
    p. switch    [1120, hi, lo, ns, actual, valid, demand]
    loop setpt   [1050, hi, lo, ns, setpoint, ?, ?]
    fridge state [5000, hi, lo, ns, major, minor, ?]
    rag_status   [severity]
    timestamps:  (hi * 2**32 + lo) seconds + ns nanoseconds since the Unix epoch
"""
import math
import time

from . import mapping as M

# Copied from the DECS GUI state lookup shipped with the existing dashboard
# (campus/public/schematic-layout.json, "stateLookup").
MAJOR = {0: "IDLE", 2000: "PUMPING", 4000: "CONDENSING", 5000: "CIRCULATING", 8000: "WARMING UP",
         100000: "CLEANING TRAP COLD", 110000: "SAMPLE EXCHANGE"}
MINOR = {0: "", 1000: "Pump Down", 1100: "Prime DU", 1110: "Emptying DU", 1120: "Spinning down turbo(s)",
         1150: "Priming DU", 1151: "Charging cold trap", 1153: "Priming DU (pumps)", 1156: "Priming DU (still)",
         1157: "Charging still line", 1200: "Evacuating OVC", 1230: "Pre-cooling (GGHS on)",
         1260: "Pre-cooling (GGHS off)", 1261: "Pre-cooling (circulating)", 1270: "Pre-cooling (adding mix)",
         4000: "Condensing", 4050: "Collecting mix from still", 4100: "Condensing (initial)",
         4200: "Waiting for MC", 4300: "Adding mix", 4400: "Recooling", 4500: "Recooling (sorb)",
         4600: "Spinning up turbo(s)", 5000: "Bypass Off", 5250: "Bypass Off High Flow", 5500: "Bypass On",
         5750: "Quiet Mode", 8000: "Equalising tank pressure", 8500: "Spinning down turbo(s)",
         9000: "Collecting mix (initial)", 9200: "Collecting mix", 9400: "Flushing", 9600: "Flushing (wait)",
         9900: "Collecting mix (final)", 9990: "Warming up", 100000: "Circulating (bypass off)",
         100100: "Bypassing trap", 100200: "Isolating trap", 100300: "Empty trap", 100400: "Emptying trap",
         100500: "Waiting for condense pressure to drop", 100600: "Connect pump",
         100700: "Evacuating service line", 100800: "Prepare to pump", 100900: "Start pumping",
         101000: "Cleaning trap", 101100: "Stop pumping", 101200: "Disconnect pump", 101300: "Cooling trap",
         101400: "Opening trap inlet", 101500: "Waiting for mix to cool", 101600: "Opening trap outlet",
         101700: "Switching trap bypass off", 101800: "Cleaning trap finished", 110000: "Equalize trap",
         110100: "Spin down turbo pump(s)", 110200: "Collecting mixture", 110300: "Connect load-lock",
         110400: "Exchange sample"}
SEVERITY = {0: "Normal", 50: "Warning", 100: "Error"}
EVENT_LEVEL = {10001: "Emergency", 10002: "Alert", 10003: "Critical", 10004: "Error", 10005: "Warning",
               10006: "Notice", 10007: "Info", 10008: "User"}
STATE_TYPES = (1000, 1030, 1120)


def now_ms():
    return time.time_ns() // 1_000_000


def _num(v):
    return type(v) in (int, float) and math.isfinite(v)


def source_ms(record):
    """Source timestamp in Unix ms, or None if absent/invalid."""
    if not isinstance(record, (list, tuple)) or len(record) < 4:
        return None
    hi, lo, ns = record[1:4]
    if not all(type(x) is int for x in (hi, lo, ns)) or not any((hi, lo, ns)):
        return None
    if not (0 <= hi <= 0xFFFFFFFF and 0 <= lo <= 0xFFFFFFFF and 0 <= ns < 1_000_000_000):
        return None
    return (hi * 2**32 + lo) * 1000 + ns // 1_000_000


def measurement(record, kind):
    """Decode temperature (0) / pressure (10) / heater (1040) records."""
    expected = {"temperature": 0, "pressure": 10, "heater": 1040}[kind]
    length = 8 if kind == "heater" else 6
    if not isinstance(record, (list, tuple)) or len(record) < length or record[0] != expected:
        return None
    if not _num(record[4]) or type(record[5]) is not bool:
        return None
    valid = record[5]
    out = {"value": record[4] if valid else None, "raw": record[4], "valid": valid,
           "sourceTs": source_ms(record)}
    if kind == "heater":
        out["demand"] = record[6] if _num(record[6]) else None
        out["enabled"] = record[7] if type(record[7]) is bool else None
    return out


def device_state(record, group):
    """Decode valve / pump / switch records -> actual & demand text."""
    if not isinstance(record, (list, tuple)) or len(record) < 6 or record[0] not in STATE_TYPES:
        return None
    if record[5] is not True:
        return {"actual": "Unavailable", "demand": None, "valid": False, "sourceTs": source_ms(record)}

    def text(v):
        if v not in (0, 1):
            return "State %s" % v if _num(v) else "Unknown"
        if group == "pump":
            return "On" if v else "Off"
        return "Open" if v else "Closed"

    demand = record[6] if len(record) > 6 else None
    out = {"actual": text(record[4]), "demand": text(demand) if group != "switch" and _num(demand) else None,
           "valid": True, "sourceTs": source_ms(record)}
    if group == "switch":
        # Manual p.408: contact_position 0 = closed, 1 = open; pressure_state 0 = normal, 1 = alarm.
        out["alarm"] = demand == 1 if _num(demand) else None
        out["pressure"] = {0: "Normal", 1: "Alarm"}.get(demand, "Unknown")
    return out


def fridge_state(record):
    if not isinstance(record, (list, tuple)) or len(record) < 6 or record[0] != 5000:
        return {"major": "Unavailable", "minor": "", "codes": None}
    major, minor = record[4], record[5]
    return {"major": MAJOR.get(major, "State %s" % major), "minor": MINOR.get(minor, "Stage %s" % minor),
            "codes": [major, minor], "sourceTs": source_ms(record)}


def ui_state(major_code, minor_code):
    """Best-effort mapping to the Proteox Control UI's state keys. None when not representable."""
    if major_code == 0:
        return "IDLE"
    if major_code == 2000:
        if minor_code in (1230,):
            return "GGHS_ON"
        if minor_code in (1260, 1261, 1270):
            return "GGHS_OFF"
        return "PUMP_DOWN"
    if major_code == 4000:
        return "CONDENSING"
    if major_code == 5000:
        return "CIRCULATING"
    if major_code == 8000:
        return "WARMING" if minor_code == 9990 else "COLLECT"
    return None


def rag(record):
    if isinstance(record, (list, tuple)) and record and type(record[0]) is int:
        return SEVERITY.get(record[0], "Status %s" % record[0])
    if type(record) is int:
        return SEVERITY.get(record, "Status %s" % record)
    return None


def pump_count(record):
    """operating_hours.count records: [1200, hi, lo, ns, count, valid?]. Validity may be omitted."""
    if not isinstance(record, (list, tuple)) or len(record) not in (4, 5, 6) or record[0] != 1200:
        return None
    count = record[4] if len(record) >= 5 and type(record[4]) is int else None
    valid = record[5] if len(record) == 6 and type(record[5]) is bool else None
    return {"value": count if valid is not False else None, "valid": valid, "sourceTs": source_ms(record)}


def equipment_value(record):
    """Pump / compressor telemetry: [type, hi, lo, ns, value, valid?, ...]. Some records omit the flag."""
    if not isinstance(record, (list, tuple)) or len(record) < 5 or not _num(record[4]):
        return None, None
    valid = record[5] if len(record) > 5 and type(record[5]) is bool else None
    return (None if valid is False else record[4]), valid


def text_record(record):
    if isinstance(record, str):
        return record
    if isinstance(record, (list, tuple)) and record and isinstance(record[0], str):
        return record[0]
    return ""


def issues_text(record):
    rows = record if isinstance(record, (list, tuple)) else []
    if rows and type(rows[0]) is int:
        rows = [rows]  # a single unwrapped [level, id, text] entry
    if len(rows) == 1 and isinstance(rows[0], (list, tuple)) and rows[0] and isinstance(rows[0][0], (list, tuple)):
        rows = rows[0]
    out = []
    for r in rows:
        if isinstance(r, (list, tuple)) and len(r) >= 3:
            out.append("%s %s - %s" % (EVENT_LEVEL.get(r[0], "Event"), r[1], str(r[2])[:512]))
    return out


def _entry(records, uri):
    item = records.get(uri)
    if not isinstance(item, dict) or item.get("error"):
        return None, None
    return item.get("record"), item.get("receivedAt")


def build_snapshot(records, latest=None, water=None, *, fridge_source="none", stale_ms=30000, state_stale_ms=360000, now=None):
    """Merge DECS records (uri -> {record, receivedAt}) with VISA readings from /api/latest.

    ``latest`` readings (2 s cadence, explicit validity) take precedence for analog values;
    DECS records fill everything else (states, 3SP-PG-01, sorb heater, fridge state).
    """
    now = now or now_ms()
    readings = {r.get("sensor"): r for r in (latest or []) if isinstance(r, dict)}

    def stale(received, limit=stale_ms):
        # Discrete states publish on change (quiet channels are re-read every 5 min upstream),
        # so they use the longer state_stale_ms limit.
        return received is None or now - received > limit

    def from_latest(visa, unit):
        r = readings.get(visa) if visa else None
        if not r:
            return None
        return {"value": r.get("value"), "unit": r.get("unit") or unit, "valid": r.get("measurementValid"),
                "sourceTs": r.get("sourceTimestamp"), "receivedAt": r.get("receivedAt"),
                "stale": bool(r.get("stale")) or stale(r.get("receivedAt")),
                "error": r.get("error"), "via": "visa"}

    def own(uri, kind):
        """A fresh, valid reading from this gateway's own DECS session wins any conflict."""
        item = records.get(uri) if uri else None
        if not isinstance(item, dict) or item.get("via") != "decs-direct" or item.get("error") or stale(item.get("receivedAt")):
            return False
        m = measurement(item.get("record"), kind)
        return m is not None and m["valid"] is not False

    def analog(kind, uri, visa, unit, label):
        out = None if own(uri, kind) else from_latest(visa, unit)
        if out is None:
            rec, received = _entry(records, uri)
            m = measurement(rec, kind)
            if m is None:
                out = {"value": None, "unit": unit, "valid": None, "sourceTs": None, "receivedAt": received,
                       "stale": True, "error": "Reading unavailable", "via": None}
            else:
                out = {"value": m["value"], "unit": unit, "valid": m["valid"], "sourceTs": m["sourceTs"],
                       "receivedAt": received, "stale": stale(received),
                       "error": None if m["valid"] else "DECS reports this reading as invalid",
                       "via": "decs-direct" if (records.get(uri) or {}).get("via") == "decs-direct" else "decs"}
        out["label"] = label
        return out

    snap = {"generatedAt": now, "readOnly": True, "source": {"fridge": fridge_source}}

    st_rec, st_rx = _entry(records, M.FRIDGE_URIS["state"])
    fs = fridge_state(st_rec)
    codes = fs.get("codes") or [None, None]
    monitored_rec, _ = _entry(records, M.FRIDGE_URIS["monitored_entity"])
    monitored = None
    if isinstance(monitored_rec, (list, tuple)) and len(monitored_rec) >= 2 and monitored_rec[1]:
        monitored = str(monitored_rec[1])
    health_rec, _ = _entry(records, M.FRIDGE_URIS["rag_status"])
    err_rec, _ = _entry(records, M.FRIDGE_URIS["active_errors"])
    snap["fridge"] = {
        "major": fs["major"], "minor": fs["minor"], "codes": fs.get("codes"),
        "uiState": ui_state(*codes) if codes[0] is not None else None,
        "bypass": codes[1] == 5500 if codes[1] is not None else None,
        "message": text_record(_entry(records, M.FRIDGE_URIS["status_message"])[0]),
        "condition": text_record(_entry(records, M.FRIDGE_URIS["exit_condition"])[0]),
        "monitored": monitored, "health": rag(health_rec), "issues": issues_text(err_rec),
        "receivedAt": st_rx, "stale": stale(st_rx, state_stale_ms),
    }

    # Control mode. Reading through the router means remote access; DECS logs every other
    # session out in local mode, so a fresh feed implies Remote unless DECS says otherwise.
    cm_rec, _ = _entry(records, M.SESSION_URIS["control_mode"])
    ctl_rec, _ = _entry(records, M.SESSION_URIS["controller"])
    if isinstance(cm_rec, (list, tuple)) and cm_rec and type(cm_rec[0]) is int:
        mode, inferred = ("Remote" if cm_rec[0] == 1 else "Local"), False
    else:
        mode, inferred = (None if snap["fridge"]["stale"] else "Remote"), True
    controller = None
    if isinstance(ctl_rec, (list, tuple)) and len(ctl_rec) >= 2 and ctl_rec[0]:
        controller = str(ctl_rec[1])[:64]
    snap["control"] = {"mode": mode, "inferred": inferred, "controller": controller,
                       "controlled": None if ctl_rec is None else bool(controller),
                       "viewer": "read-only reads; control is claimed only on request (see operate)"}

    snap["temperatures"] = {i: analog("temperature", uri, visa, "K", label) for i, label, visa, uri in M.TEMPERATURES}
    snap["pressures"] = {i: analog("pressure", uri, visa, "Pa", label) for i, label, visa, uri in M.PRESSURES}

    heaters = {}
    for i, label, visa, power_uri, sp_uri in M.HEATERS:
        h = analog("heater", power_uri, visa, "W", label)
        rec, _ = _entry(records, power_uri)
        m = measurement(rec, "heater")
        h["demand"] = m["demand"] if m else None
        h["enabled"] = m["enabled"] if m else None
        h["on"] = bool(m and (m["enabled"] or (m["value"] or 0) > 0)) if m else None
        sp_rec, _ = _entry(records, sp_uri) if sp_uri else (None, None)
        h["setpoint"] = sp_rec[4] if isinstance(sp_rec, (list, tuple)) and len(sp_rec) > 4 and _num(sp_rec[4]) else None
        heaters[i] = h
    snap["heaters"] = heaters

    def states(items, group):
        out = {}
        for i, base in items:
            rec, received = _entry(records, base + ".state")
            d = device_state(rec, group) or {"actual": "Unavailable", "demand": None, "valid": None, "sourceTs": None}
            d.update(receivedAt=received, stale=stale(received, state_stale_ms), health=rag(_entry(records, base + ".rag_status")[0]))
            out[i] = d
        return out

    snap["valves"] = states(M.VALVES, "valve")
    snap["switches"] = states(M.SWITCHES, "switch")
    snap["manualValves"] = {i: {"actual": "Unobservable", "note": "No position sensor"} for i in M.MANUAL_VALVES}

    pumps = states([(i, base) for i, _, base, *_ in M.PUMPS], "pump")
    for i, label, _, rt_visa, sv_visa, rt_uri, due in M.PUMPS:
        p = pumps[i]
        p["label"] = label
        r = readings.get(rt_visa)
        if r:
            p["runtimeHours"] = r.get("value")
        else:
            c = pump_count(_entry(records, rt_uri)[0])
            p["runtimeHours"] = c["value"] if c else None
        sv = readings.get(sv_visa) if sv_visa else None
        if sv:
            p["serviceHours"] = sv.get("value")
        elif due is not None and p["runtimeHours"] is not None:
            p["serviceHours"] = due - p["runtimeHours"]
        else:
            p["serviceHours"] = None
        p["serviceDueHours"] = due
    # Turbo speed, bearing and motor (direct DECS only). A stopped turbo keeps spinning for minutes.
    for i, label, uri, kind in M.TURBO_TELEMETRY:
        rec, received = _entry(records, uri)
        if rec is None:
            continue
        value, valid = equipment_value(rec)
        if kind == "temperature" and value is not None:
            value -= 273.15
        pid, key = i.split(":")
        pumps[pid][key] = {"label": label, "uri": uri, "value": round(value, 3) if value is not None else None,
                           "unit": {"speed": "Hz", "temperature": "degC", "power": "W"}[kind], "valid": valid,
                           "sourceTs": source_ms(rec), "receivedAt": received, "stale": stale(received)}
        if kind == "speed":
            pumps[pid][key]["full"] = M.TURBO_FULL_HZ
    groups = states([(i, base) for i, _, base in M.PUMP_GROUPS], "pump")
    snap["pumps"] = pumps
    snap["pumpGroups"] = groups

    ptr = pumps["PTR-01"]["actual"]
    snap["cooler"] = {"state": {"On": "running", "Off": "off"}.get(ptr, "unknown"), "device": "3CL-PTR-01",
                      "health": groups["PTR"].get("health")}

    # PTR compressor telemetry (direct DECS only). DECS reports temperatures in K; shown in degC.
    comp = {}
    for i, label, uri, kind in M.PTR_TELEMETRY:
        item = records.get(uri)
        if not isinstance(item, dict):
            continue
        if item.get("error"):
            if item["error"] in ("wamp.error.invalid_uri", "wamp.error.no_such_procedure"):
                continue  # this compressor model does not provide the channel
            comp[i] = {"label": label, "value": None, "valid": None, "stale": True, "error": item["error"]}
            continue
        rec, received = item.get("record"), item.get("receivedAt")
        ok = isinstance(rec, (list, tuple)) and len(rec) >= 6 and _num(rec[4]) and type(rec[5]) is bool
        value = (rec[4] - 273.15 if kind == "temperature" else rec[4]) if ok and rec[5] else None
        comp[i] = {"label": label, "uri": uri, "value": round(value, 3) if value is not None else None,
                   "unit": {"temperature": "degC", "pressure": "Pa", "current": "A"}[kind],
                   "valid": rec[5] if ok else None, "sourceTs": source_ms(rec), "receivedAt": received,
                   "stale": stale(received)}
    if comp:
        w_in, w_out = (comp.get("PTR-01:water-in") or {}).get("value"), (comp.get("PTR-01:water-out") or {}).get("value")
        snap["ptrCompressor"] = {"channels": comp,
                                 "model": "SHI F-100" if "PTR-01:helium-cooler" in comp else
                                          "Cryomech CPxxxxA" if "PTR-01:oil" in comp else None,
                                 "waterDeltaK": round(w_out - w_in, 2) if w_in is not None and w_out is not None else None,
                                 "health": rag(_entry(records, M.PTR_BASE + ".rag_status")[0])}
    else:
        snap["ptrCompressor"] = None

    ups_rec, ups_rx = _entry(records, M.UPS_URIS["state"])
    ups_state = ups_rec[4] if isinstance(ups_rec, (list, tuple)) and len(ups_rec) > 4 else None
    snap["ups"] = {"state": {0: "On mains", 10: "On battery", 20: "Critical"}.get(ups_state, "Unknown" if ups_rec is None else "State %s" % ups_state),
                   "code": ups_state, "health": rag(_entry(records, M.UPS_URIS["rag_status"])[0]), "receivedAt": ups_rx,
                   "available": ups_rec is not None}

    snap["water"] = water
    if water is None:
        r = readings.get("chilled_water_intake")
        if r:
            snap["water"] = {"value": r.get("value"), "raw": r.get("rawValue", r.get("value")), "unit": "degC",
                             "sourceTimestampText": r.get("sourceTimestampText"), "receivedAt": r.get("receivedAt"),
                             "valid": r.get("measurementValid"), "stale": bool(r.get("stale")),
                             "via": "proteox-dashboard", "freshness": "unknown" if r.get("sourceTimestamp") is None else "verified"}
    snap["stale"] = snap["fridge"]["stale"] and all(t["stale"] for t in snap["temperatures"].values())
    return snap


def numeric_rows(snap):
    """Flatten a snapshot into (channel, value, valid, sourceTs) rows for logging."""
    rows = []
    for group in ("temperatures", "pressures", "heaters"):
        for i, r in snap.get(group, {}).items():
            rows.append((i, r.get("value"), r.get("valid"), r.get("sourceTs")))
    for i, r in snap.get("heaters", {}).items():   # the closed-loop setpoint, so its card can plot it too
        if _num(r.get("setpoint")):
            rows.append((i + ":setpoint", r["setpoint"], r.get("valid"), r.get("sourceTs")))
    for i, p in snap.get("pumps", {}).items():
        rows.append((i + ":runtime", p.get("runtimeHours"), None, None))
        if p.get("serviceDueHours") is not None:
            rows.append((i + ":service", p.get("serviceHours"), None, None))
    for i, _, _, _ in M.TURBO_TELEMETRY:
        pid, key = i.split(":")
        t = (snap.get("pumps", {}).get(pid) or {}).get(key)
        if t:
            rows.append((i, t["value"], t["valid"], t["sourceTs"]))
    for x in snap.get("extra") or []:   # values added in Settings > Panels & data
        if x.get("available") and not x.get("stale") and _num(x.get("value")):
            rows.append(("x:" + x["uri"], x["value"], x.get("valid"), None))
    w = snap.get("water")
    if w:
        rows.append(("CW-IN", w.get("value"), w.get("valid"), None))
        rows.append(("CW-IN-RAW", w.get("raw"), w.get("valid"), None))
    for i, r in ((snap.get("ptrCompressor") or {}).get("channels") or {}).items():
        rows.append((i, r.get("value"), r.get("valid"), r.get("sourceTs")))
    return rows


def discrete_state(snap):
    """Flatten discrete states (for change logging)."""
    out = {"fridge": "%s / %s" % (snap["fridge"]["major"], snap["fridge"]["minor"]),
           "wait": (snap["fridge"].get("condition") or "").strip()}   # what DECS waits for; also dates the progress bar
    for group in ("valves", "pumps", "pumpGroups", "switches"):
        for i, d in snap.get(group, {}).items():
            out[i] = d.get("actual")
    for i, h in snap.get("heaters", {}).items():
        out[i + ":enabled"] = str(h.get("enabled"))
    out["cooler"] = snap["cooler"]["state"]
    return out
