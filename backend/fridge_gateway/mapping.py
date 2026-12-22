"""Channel catalogue.

One canonical ID per physical quantity (the IDs the Proteox Control UI already uses),
mapped to every upstream name:

* ``visa``  - sensor ID in the existing dashboard (8088 ``/api/latest``) and the
              PostgreSQL API (8090 ``/api/v1/data``). These are the DECS-VISA command names.
* ``uri``   - the oi.DECS WAMP topic/procedure that the existing observer bridge reads.

Verified against the live system on 2026-12-20 (see docs/API-MAPPING.md).
"""
import re

PROTEOX = "oi.decs.proteox."
THERMAL = "oi.decs.temperature_control."

# id, label, visa sensor id, DECS uri
TEMPERATURES = [
    ("PTR1-PT1-S", "PTR stage 1", "get_PT1_T1", THERMAL + "PTR1_PT1_S.temperature"),
    ("PTR1-PT2-S", "PTR stage 2", "get_PT2_T1", THERMAL + "PTR1_PT2_S.temperature"),
    ("DRI-PT1-S", "PT1 plate", "get_DR1_T", THERMAL + "DRI_PT1_S.temperature"),
    ("DRI-PT2-S", "PT2 plate", "get_DR2_T", THERMAL + "DRI_PT2_S.temperature"),
    ("DRI-STL-S", "Still", "get_STILL_T", THERMAL + "DRI_STL_S.temperature"),
    ("DRI-CLD-S", "Cold plate", "get_CP_T", THERMAL + "DRI_CLD_S.temperature"),
    ("DRI-MIX-S", "Mixing chamber", "get_MC_T", THERMAL + "DRI_MIX_CL.DRI_MIX_S.temperature"),
    ("SRB-GGS-S", "Sorb", "get_SRB_T", THERMAL + "SRB_GGS_CL.SRB_GGS_S.temperature"),
]

PRESSURES = [
    ("3CL-PG-01", "Mixture tank", "get_P1_P", PROTEOX + "3CL_PG_01.pressure"),
    ("3CL-PG-02", "Turbo inlet", "get_P2_P", PROTEOX + "3CL_PG_02.pressure"),
    ("3CL-PG-03", "Still line", "get_P3_P", PROTEOX + "3CL_PG_03.pressure"),
    ("3CL-PG-04", "Forepump exhaust", "get_P4_P", PROTEOX + "3CL_PG_04.pressure"),
    ("3CL-PG-05", "Compressor output pressure", "get_P5_P", PROTEOX + "3CL_PG_05.pressure"),
    ("3CL-PG-06", "Condensing pressure", "get_P6_P", PROTEOX + "3CL_PG_06.pressure"),
    # Not polled by the existing VISA collector; only available from DECS records.
    ("3SP-PG-01", "Service panel", None, PROTEOX + "3SP_PG_01.pressure"),
    ("OVC-PG-01", "OVC", "get_OVC_P", PROTEOX + "OVC_PG_01.pressure"),
]

# id, label, visa sensor id (power), power uri, loop setpoint uri
HEATERS = [
    ("DRI-MIX-H", "Mixing chamber", "get_MC_H",
     THERMAL + "DRI_MIX_CL.DRI_MIX_H.power", THERMAL + "DRI_MIX_CL.setpoint"),
    ("DRI-STL-H", "Still", "get_STILL_H", THERMAL + "DRI_STL_H.power", None),
    ("SRB-GGS-H", "Sorb", None,
     THERMAL + "SRB_GGS_CL.SRB_GGS_H.power", THERMAL + "SRB_GGS_CL.setpoint"),
]

# id, DECS base uri (append .state / .rag_status)
VALVES = [("AV-%02d" % n, PROTEOX + "3CL_GHS.3CL_AV_%02d" % n) for n in range(1, 9)] + [
    ("OVC-AV-01", PROTEOX + "OVC_AV_01"),
]

SWITCHES = [
    ("PS-02", PROTEOX + "3CL_GHS.3CL_PS_02"),
    ("PS-03", PROTEOX + "3CL_GHS.3CL_PS_03"),
]

# id, label, state base uri, runtime visa sensor, service-hours sensor, runtime uri, service due hours
PUMPS = [
    ("CP-01", "Compressor", PROTEOX + "3CL_CP_01", "get_CP01_RUNTIME",
     "CP01_SERVICE_HOURS", PROTEOX + "3CL_CP_01.operating_hours.count", 8000),
    ("FP-01", "Forepump", PROTEOX + "3CL_FP_01", "get_FP01_RUNTIME",
     "FP01_SERVICE_HOURS", PROTEOX + "3CL_FP_01.operating_hours.count", 22000),
    ("TP-01", "Turbo pump", PROTEOX + "3CL_TP.3CL_TP_01", "get_TP01_RUNTIME",
     None, PROTEOX + "3CL_TP.3CL_TP_01.operating_hours.count", None),
    ("PTR-01", "PTR compressor", PROTEOX + "3CL_PTR.3CL_PTR_01", "get_PTR01_RUNTIME",
     None, PROTEOX + "3CL_PTR.3CL_PTR_01.operating_hours.count", None),
]

# Device groups that publish a combined state.
PUMP_GROUPS = [("TP", "Turbo group", PROTEOX + "3CL_TP"), ("PTR", "Pulse-tube group", PROTEOX + "3CL_PTR")]

# PTR compressor telemetry (manual MAN-NS-0002 rev H pp.381-384: "E" = getter, called without
# parameters). Cryomech CPxxxxA and SHI F-100 variants; URIs that do not exist on this system
# simply return no_such_procedure and are reported unavailable. Only the direct DECS session
# reads these (the SD2 dashboard does not).
PTR_BASE = PROTEOX + "3CL_PTR.3CL_PTR_01"
# id, label, uri, record kind
PTR_TELEMETRY = [
    ("PTR-01:water-in", "Water in", PTR_BASE + ".inlet_water.temperature", "temperature"),
    ("PTR-01:water-out", "Water out", PTR_BASE + ".outlet_water.temperature", "temperature"),
    ("PTR-01:water-out2", "Water out 2", PTR_BASE + ".outlet2_water.temperature", "temperature"),
    ("PTR-01:helium", "He discharge", PTR_BASE + ".helium.temperature", "temperature"),
    ("PTR-01:helium-cooler", "He cooler", PTR_BASE + ".cooler_helium.temperature", "temperature"),
    ("PTR-01:helium-cooler2", "He cooler 2", PTR_BASE + ".cooler2_helium.temperature", "temperature"),
    ("PTR-01:helium-comp2", "He compressor 2", PTR_BASE + ".compresor2_helium.temperature", "temperature"),
    ("PTR-01:oil", "Oil", PTR_BASE + ".oil.temperature", "temperature"),
    ("PTR-01:p-high", "High side", PTR_BASE + ".high_side.pressure", "pressure"),
    ("PTR-01:p-low", "Low side", PTR_BASE + ".low_side.pressure", "pressure"),
    ("PTR-01:motor", "Motor current", PTR_BASE + ".motor.current", "current"),
]

# Turbo telemetry (pure getters, read on this system 2026-12-21). Only the direct DECS session has it.
# The speed is the group's (3CL_TP.speed, one turbo here); Hz, like DECS's own "turbo(s) > 818 Hz" conditions.
TURBO_FULL_HZ = 820   # full speed: DECS treats the turbo as up to speed above 818 Hz
TURBO_TELEMETRY = [
    ("TP-01:speed", "Turbo speed", PROTEOX + "3CL_TP.speed", "speed"),
    ("TP-01:bearing", "Turbo bearing", PROTEOX + "3CL_TP.3CL_TP_01.bearing.temperature", "temperature"),
    ("TP-01:power", "Turbo motor power", PROTEOX + "3CL_TP.3CL_TP_01.motor.power", "power"),
]

# UPS for the gas and control racks (manual p.407-408, OiUpsStateRecord: 0 normal, 10 on battery, 20 critical).
UPS_URIS = {"state": PROTEOX + "AUX_UPS.state", "rag_status": PROTEOX + "AUX_UPS.rag_status"}

# Manual valves drawn on the P&ID. They have no position sensor; their state is unobservable.
MANUAL_VALVES = ["MV-01", "MV-02", "MV-03", "MV-04", "MV-05", "MV-06", "3SP-MV-01", "3SP-MV-02"]

# id, label, sensor id in the 8088/8090 API
WATER = [
    ("CW-IN", "Chilled water intake (spike filtered)", "chilled_water_intake"),
    ("CW-IN-RAW", "Chilled water intake (raw)", "chilled_water_intake_raw"),
]

FRIDGE_URIS = {
    "state": PROTEOX + "state",
    "status_message": PROTEOX + "status_message",
    "exit_condition": PROTEOX + "exit_condition",
    "monitored_entity": PROTEOX + "monitored_entity",
    "rag_status": PROTEOX + "rag_status",
    "active_errors": PROTEOX + "active_errors",
}


# Session-manager getters. The Oxford DECS-VISA client reads these before deciding whether it
# may claim control; this service only reads them (never claims). Not available via 8088.
SESSION_URIS = {
    "control_mode": "oi.decs.sessionmanager.system_control_mode",   # [1] = remote, else local
    "controller": "oi.decs.sessionmanager.system_controller",       # [flag, user] (flag 0 = nobody)
}


def readable_uris():
    """Every DECS URI this service may read. Used as the hard allowlist for the direct path."""
    uris = set(FRIDGE_URIS.values()) | set(SESSION_URIS.values())
    uris.update(u for *_, u in TEMPERATURES)
    uris.update(u for *_, u in PRESSURES)
    for _, _, _, power, setpoint in HEATERS:
        uris.add(power)
        if setpoint:
            uris.add(setpoint)
    for _, base in VALVES + SWITCHES:
        uris.update((base + ".state", base + ".rag_status"))
    for _, _, base, _, _, runtime, _ in PUMPS:
        uris.update((base + ".state", runtime))
    for _, _, base in PUMP_GROUPS:
        uris.add(base + ".state")
    # Only URIs the existing observer bridge already reads in production are allowed.
    # (3CL_PTR.rag_status is deliberately absent: it has never been read on this system.)
    uris.update((PROTEOX + "3CL_TP.rag_status", PROTEOX + "3CL_CP_01.rag_status",
                 PROTEOX + "3CL_FP_01.rag_status"))
    # PTR compressor getters (manual pp.381-384, type "E").
    uris.update(uri for _, _, uri, _ in PTR_TELEMETRY)
    uris.update(uri for _, _, uri, _ in TURBO_TELEMETRY)
    uris.update((PROTEOX + "3CL_PTR.rag_status", PTR_BASE + ".rag_status"))
    uris.update(UPS_URIS.values())
    for _, _, _, uri in PRESSURES:
        uris.add(uri.rsplit(".", 1)[0] + ".rag_status")
    return frozenset(uris)


def numeric_channels():
    """(id, kind, unit, label, visa id) for every logged numeric channel."""
    out = [(i, "temperature", "K", label, visa) for i, label, visa, _ in TEMPERATURES]
    out += [(i, "pressure", "Pa", label, visa) for i, label, visa, _ in PRESSURES]
    out += [(i, "heater", "W", label, visa) for i, label, visa, _, _ in HEATERS]
    out += [(i + ":runtime", "runtime", "h", label + " runtime", rt) for i, label, _, rt, _, _, _ in PUMPS]
    out += [(i + ":service", "service", "h", label + " time to service", sv)
            for i, label, _, _, sv, _, _ in PUMPS if sv]
    out += [(i, "water", "degC", label, sid) for i, label, sid in WATER]
    units = {"temperature": "degC", "pressure": "Pa", "current": "A", "speed": "Hz", "power": "W"}
    out += [(i, "ptr", units[kind], label, None) for i, label, _, kind in PTR_TELEMETRY]
    out += [(i, "turbo", units[kind], label, None) for i, label, _, kind in TURBO_TELEMETRY]
    return out


CHANNELS = {c[0]: {"id": c[0], "kind": c[1], "unit": c[2], "label": c[3], "upstreamSensor": c[4]}
            for c in numeric_channels()}


# ---- Endpoint table: one place to rename / correct any DECS URI or VISA sensor id -------------
# A system profile (config/systems/<fridge>.json) and the Settings dialog can override entries;
# apply_endpoints() rebuilds the tables above. Only reads are ever made from these names.

def _endpoint_defaults():
    ep = {}
    for i, label, visa, uri in TEMPERATURES:
        ep[i] = {"kind": "temperature", "label": label, "uri": uri, "visa": visa}
    for i, label, visa, uri in PRESSURES:
        ep[i] = {"kind": "pressure", "label": label, "uri": uri, "visa": visa}
    for i, label, visa, power, sp in HEATERS:
        ep[i] = {"kind": "heater", "label": label, "uri": power, "visa": visa}
        if sp:
            ep[i + ":setpoint"] = {"kind": "setpoint", "label": label + " loop setpoint", "uri": sp}
    for i, base in VALVES:
        ep[i] = {"kind": "valve", "label": i, "uri": base + ".state"}
    for i, base in SWITCHES:
        ep[i] = {"kind": "switch", "label": i, "uri": base + ".state"}
    for i, label, base, rt_visa, sv_visa, rt_uri, due in PUMPS:
        ep[i] = {"kind": "pump", "label": label, "uri": base + ".state", "serviceDueHours": due}
        ep[i + ":runtime"] = {"kind": "runtime", "label": label + " runtime", "uri": rt_uri, "visa": rt_visa}
        if sv_visa:
            ep[i + ":service"] = {"kind": "service", "label": label + " time to service", "visa": sv_visa}
    for i, label, base in PUMP_GROUPS:
        ep[i] = {"kind": "pumpgroup", "label": label, "uri": base + ".state"}
    for i, label, uri, kind in PTR_TELEMETRY:
        ep[i] = {"kind": "ptr-" + kind, "label": label, "uri": uri}
    for i, label, uri, kind in TURBO_TELEMETRY:
        ep[i] = {"kind": "turbo-" + kind, "label": label, "uri": uri}
    for k, uri in UPS_URIS.items():
        ep["UPS:" + k] = {"kind": "ups", "label": "UPS " + k, "uri": uri}
    for k, uri in FRIDGE_URIS.items():
        ep["fridge:" + k] = {"kind": "fridge", "label": "Fridge " + k.replace("_", " "), "uri": uri}
    for k, uri in SESSION_URIS.items():
        ep["session:" + k] = {"kind": "session", "label": k.replace("_", " "), "uri": uri}
    for i, label, sid in WATER:
        ep[i] = {"kind": "water", "label": label, "visa": sid}
    return ep


DEFAULT_ENDPOINTS = _endpoint_defaults()
ENDPOINTS = {k: dict(v) for k, v in DEFAULT_ENDPOINTS.items()}
_URI_RE = re.compile(r"^oi\.decs\.[A-Za-z0-9_.]{3,200}$")
_VISA_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_STATE_KINDS = ("valve", "switch", "pump", "pumpgroup")


def validate_endpoint_overrides(value):
    """{id: {"uri": ..., "visa": ..., "label": ...} | null}. Names only; nothing is ever written."""
    if not isinstance(value, dict):
        raise ValueError("endpoints must be an object")
    out = {}
    for key, spec in value.items():
        if key not in DEFAULT_ENDPOINTS:
            raise ValueError("unknown endpoint id %s" % key)
        if spec is None:
            out[key] = None
            continue
        if not isinstance(spec, dict) or set(spec) - {"uri", "visa", "label"}:
            raise ValueError("%s: use uri, visa and/or label" % key)
        clean = {}
        if "uri" in spec:
            uri = str(spec["uri"]).strip()
            if not _URI_RE.match(uri) or re.search(r"(^|\.)(set_|claim|relinquish|publish|eventlog|reset|start|stop)", uri, re.I):
                raise ValueError("%s: not a readable oi.decs URI" % key)
            if DEFAULT_ENDPOINTS[key]["kind"] in _STATE_KINDS and not uri.endswith(".state"):
                raise ValueError("%s: state URIs must end with .state" % key)
            clean["uri"] = uri
        if "visa" in spec:
            visa = spec["visa"]
            if visa not in (None, "") and not _VISA_RE.match(str(visa)):
                raise ValueError("%s: sensor id must be letters, digits, _" % key)
            clean["visa"] = visa or None
        if "label" in spec:
            clean["label"] = str(spec["label"])[:40]
        out[key] = clean
    return out


def apply_endpoints(*layers):
    """Rebuild the module tables from defaults + override layers (profile, then user)."""
    global TEMPERATURES, PRESSURES, HEATERS, VALVES, SWITCHES, PUMPS, PUMP_GROUPS, PTR_TELEMETRY, TURBO_TELEMETRY
    global UPS_URIS, FRIDGE_URIS, SESSION_URIS, WATER, ENDPOINTS, CHANNELS
    ep = {k: dict(v) for k, v in DEFAULT_ENDPOINTS.items()}
    for layer in layers:
        for k, spec in (layer or {}).items():
            if k in ep and spec:
                ep[k].update({x: y for x, y in spec.items() if x in ("uri", "visa", "label")})
    E = ep
    TEMPERATURES = [(i, E[i]["label"], E[i].get("visa"), E[i]["uri"]) for i, *_ in _ORIG["TEMPERATURES"]]
    PRESSURES = [(i, E[i]["label"], E[i].get("visa"), E[i]["uri"]) for i, *_ in _ORIG["PRESSURES"]]
    HEATERS = [(i, E[i]["label"], E[i].get("visa"), E[i]["uri"], E[i + ":setpoint"]["uri"] if sp else None)
               for i, _, _, _, sp in _ORIG["HEATERS"]]
    VALVES = [(i, E[i]["uri"][:-6]) for i, _ in _ORIG["VALVES"]]
    SWITCHES = [(i, E[i]["uri"][:-6]) for i, _ in _ORIG["SWITCHES"]]
    PUMPS = [(i, E[i]["label"], E[i]["uri"][:-6], E[i + ":runtime"].get("visa"),
              (E.get(i + ":service") or {}).get("visa"), E[i + ":runtime"]["uri"], due)
             for i, _, _, _, _, _, due in _ORIG["PUMPS"]]
    PUMP_GROUPS = [(i, E[i]["label"], E[i]["uri"][:-6]) for i, _, _ in _ORIG["PUMP_GROUPS"]]
    PTR_TELEMETRY = [(i, E[i]["label"], E[i]["uri"], kind) for i, _, _, kind in _ORIG["PTR_TELEMETRY"]]
    TURBO_TELEMETRY = [(i, E[i]["label"], E[i]["uri"], kind) for i, _, _, kind in _ORIG["TURBO_TELEMETRY"]]
    UPS_URIS = {k: E["UPS:" + k]["uri"] for k in _ORIG["UPS_URIS"]}
    FRIDGE_URIS = {k: E["fridge:" + k]["uri"] for k in _ORIG["FRIDGE_URIS"]}
    SESSION_URIS = {k: E["session:" + k]["uri"] for k in _ORIG["SESSION_URIS"]}
    WATER = [(i, E[i]["label"], E[i].get("visa")) for i, _, _ in _ORIG["WATER"]]
    ENDPOINTS = ep
    CHANNELS = {c[0]: {"id": c[0], "kind": c[1], "unit": c[2], "label": c[3], "upstreamSensor": c[4]}
                for c in numeric_channels()}
    return ep


_ORIG = {"TEMPERATURES": list(TEMPERATURES), "PRESSURES": list(PRESSURES), "HEATERS": list(HEATERS),
         "VALVES": list(VALVES), "SWITCHES": list(SWITCHES), "PUMPS": list(PUMPS), "PUMP_GROUPS": list(PUMP_GROUPS),
         "PTR_TELEMETRY": list(PTR_TELEMETRY), "TURBO_TELEMETRY": list(TURBO_TELEMETRY), "UPS_URIS": dict(UPS_URIS), "FRIDGE_URIS": dict(FRIDGE_URIS),
         "SESSION_URIS": dict(SESSION_URIS), "WATER": list(WATER)}
