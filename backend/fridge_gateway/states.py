"""State logic: what the fridge is doing, what it waits for, and what could come next.

The definition (conditions, recognisable states, allowed moves, procedures, setpoints, interlocks) is data:
config/states/<fridge>.json. Setpoints and fitted options can be overridden in gateway.json (Settings >
State matrix). This module only reads a snapshot and describes it; it has no way to act on the fridge.
"""
import json
import math
import re
from collections import deque
from pathlib import Path

from . import mapping as M

RUNNING = {2000: "PUMPING", 4000: "CONDENSING", 5000: "CIRCULATING", 8000: "WARMING UP"}
_WAIT = re.compile(r"^\s*(?:now\s+)?(?:waiting for\s+)?(?:the\s+)?(.*?)\s*([<>])\s*(\d+(?:\.\d+)?)\s*(Pa|kPa|mK|K|Hz|W)\b", re.I)
_SCALE = {"kpa": 1e3, "mk": 1e-3}
TREND_MS, TREND_MIN_MS = 10 * 60000, 2 * 60000      # the rate is fitted over the last 10 min
SAMPLE_MS = 5000                                      # trend samples 5 s apart: 4 h fit in the ring
DEVICE_LOOKBACK_MS = 86400000                         # how far back the log is searched for a valve's last change


UNTIL_KEYS = ("channel", "channels", "minus", "after")


def _tests(il):
    return ([il["when"]] if "when" in il else []) + list(il.get("any", [])) + ([il["unless"]] if "unless" in il else [])


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    conds = {c["id"] for c in d["conditions"]}
    ids = [s["id"] for s in d["states"]]
    sp, opts = d["setpoints"], d.get("options", {})
    procs = {p["id"]: p for p in d["procedures"]}

    def need(ok, msg):
        if not ok:
            raise ValueError("%s: %s" % (Path(path).name, msg))

    def sp_refs(t, where):
        for k in ("below", "above", "loopAbove"):
            need(k not in t or t[k][1] in sp, "%s: unknown setpoint" % where)
    need(len(set(ids)) == len(ids), "duplicate state id")
    for s in d["states"]:
        need(set(s["true"]) <= conds, "state %s uses an unknown condition" % s["id"])
        need(s.get("option") is None or s["option"] in opts, "state %s: unknown option" % s["id"])
    seen = [frozenset(s["true"]) for s in d["states"]]
    need(len(set(seen)) == len(seen), "two states have the same conditions")
    for a in d["allowed"]:
        need(all(f is None or f in ids for f in a["from"]), "allowed: unknown state")
    for c in d["conditions"]:
        sp_refs(c["test"], "condition " + c["id"])
    for p in d["procedures"]:
        need(p.get("then") is None or p["then"] in procs, "procedure %s: unknown then" % p["id"])
        need(p.get("thenStep") is None or any(s["id"] == p["thenStep"] for s in procs[p["then"]]["steps"]), "procedure %s: unknown thenStep" % p["id"])
        for st in p["steps"]:
            u = st.get("until")
            for w in [u] + ([u["byHand"]] if u and isinstance(u.get("byHand"), dict) else []):
                if not w:
                    continue
                need(w.get("setpoint") in sp, "step %s: unknown setpoint" % st["id"])
                need(w is not u or sum(k in w for k in UNTIL_KEYS) == 1, "step %s: until needs one of %s" % (st["id"], ", ".join(UNTIL_KEYS)))
                need(w is u or sum(k in w for k in UNTIL_KEYS) <= 1, "step %s: byHand watches at most one of %s" % (st["id"], ", ".join(UNTIL_KEYS)))
            need(not u or not isinstance(u.get("byHand"), str) or u["byHand"] in sp, "step %s: unknown byHand setpoint" % st["id"])
            need(st.get("onStall") is None or st["onStall"] in procs, "step %s: unknown onStall" % st["id"])
            for want in st["devices"].values():
                need(want in ("open", "closed", "on", "off", "toggle") or
                     (isinstance(want, dict) and list(want.values())[0] in sp), "step %s: bad device target" % st["id"])
    for il in d.get("interlocks", []):
        need(il.get("kind") in ("interlock", "limit") and il.get("label") and il.get("text"), "interlock %s: kind, label, text" % il.get("id"))
        need(("when" in il) + ("any" in il) + ("opening" in il) == 1, "interlock %s: one of when, any, opening" % il["id"])
        need("opening" not in il or "unless" in il, "interlock %s: opening needs unless" % il["id"])
        need(il.get("grace") is None or il["grace"] in sp, "interlock %s: unknown grace setpoint" % il["id"])
        for t in _tests(il):
            sp_refs(t, "interlock " + il["id"])
        for k in re.findall(r"\{(\w+)\}", il["text"]):
            need(k in sp, "interlock %s: unknown setpoint {%s}" % (il["id"], k))
    return d


def validate_overrides(defn, value):
    """{"setpoints": {id: number}, "options": {id: bool}}; null or the default value removes an override."""
    if not isinstance(value, dict) or set(value) - {"setpoints", "options"}:
        raise ValueError('states must be {"setpoints": {...}, "options": {...}}')
    out = {"setpoints": {}, "options": {}}
    for k, v in (value.get("setpoints") or {}).items():
        spec = (defn or {}).get("setpoints", {}).get(k)
        if spec is None:
            raise ValueError("unknown setpoint %s" % k)
        if v is None:
            continue
        if type(v) not in (int, float) or not math.isfinite(v) or not spec["min"] <= v <= spec["max"]:
            raise ValueError("%s must be a number from %g to %g %s" % (spec["label"], spec["min"], spec["max"], spec["unit"]))
        if v != spec["default"]:
            out["setpoints"][k] = v
    for k, v in (value.get("options") or {}).items():
        spec = (defn or {}).get("options", {}).get(k)
        if spec is None:
            raise ValueError("unknown option %s" % k)
        if v is None:
            continue
        if type(v) is not bool:
            raise ValueError("%s must be true or false" % spec["label"])
        if v != spec["default"]:
            out["options"][k] = v
    return out


def effective(defn, overrides):
    o = overrides or {}
    return ({k: (o.get("setpoints") or {}).get(k, s["default"]) for k, s in defn["setpoints"].items()},
            {k: (o.get("options") or {}).get(k, s["default"]) for k, s in defn.get("options", {}).items()})


def fmt(v, unit):
    """A setpoint in words: 84000 Pa -> '84 kPa', 0.05 W -> '50 mW'."""
    if unit == "Pa" and abs(v) >= 1000:
        return "%g kPa" % (v / 1000)
    if unit == "W" and 0 < abs(v) < 1:
        return "%g mW" % (v * 1000)
    return "%g %s" % (v, unit)


def fill(text, defn, sp):
    """'{switchTrip}' in a text -> the setpoint in force, with its unit."""
    return re.sub(r"\{(\w+)\}", lambda m: fmt(sp[m.group(1)], defn["setpoints"][m.group(1)]["unit"]) if m.group(1) in sp else m.group(0), text or "")


# ---- reading a snapshot --------------------------------------------------------------------------------
def reading(snap, ch):
    """Value of a channel, or None when missing or stale."""
    if ":" in ch:
        pid, key = ch.split(":", 1)
        r = (snap.get("pumps", {}).get(pid) or {}).get(key)
    else:
        r = next((snap[g][ch] for g in ("temperatures", "pressures", "heaters") if ch in (snap.get(g) or {})), None)
    v = (r or {}).get("value")
    return v if type(v) in (int, float) and math.isfinite(v) and not r.get("stale") else None


def _actual(snap, dev):
    for g in ("valves", "pumps"):
        if dev in (snap.get(g) or {}):
            a = snap[g][dev].get("actual")
            return {"Open": "open", "Closed": "closed", "On": "on", "Off": "off"}.get(a)
    return None


def _slack(target, tol, sign):
    """The target moved towards 'done' by tol (a fraction): within 5 % counts as reached."""
    return target - sign * tol * abs(target)


def test(t, snap, sp, tol=0.0):
    """True / False, or None when a reading needed for the answer is missing. tol: thresholds count within it."""
    parts = []
    if "on" in t:
        a = _actual(snap, t["on"])
        parts.append(None if a is None else a == "on")
    for key, want in (("open", "open"), ("closed", "closed"), ("off", "off")):
        for dev in t.get(key, []):
            a = _actual(snap, dev)
            parts.append(None if a is None else a == want)
    for key, sign in (("below", -1), ("above", 1)):
        if key in t:
            v = reading(snap, t[key][0])
            parts.append(None if v is None else (v - _slack(sp[t[key][1]], tol, sign)) * sign > 0)
    if "loopAbove" in t:
        h = (snap.get("heaters") or {}).get(t["loopAbove"][0]) or {}
        parts.append(None if h.get("on") is None else bool(h["on"]) and (h.get("setpoint") or 0) > sp[t["loopAbove"][1]])
    return False if False in parts else None if None in parts else True


def recognise(defn, snap, sp, opts, proc=None):
    """(conditions, exact state or None, nearest states). With a known procedure its own states are the nearest:
    a warm-up is not "nearly condensing", even when that row happens to differ in fewer boxes."""
    have = {c["id"]: False if c.get("option") and not opts.get(c["option"]) else test(c["test"], snap, sp) for c in defn["conditions"]}
    label = {c["id"]: c["label"] for c in defn["conditions"]}
    rows = []
    for s in defn["states"]:
        if s.get("option") and not opts.get(s["option"]):
            continue
        diff = [{"id": c, "label": label[c], "want": c in s["true"], "have": have[c]} for c in have if have[c] is not (c in s["true"])]
        rows.append({"id": s["id"], "name": s["name"], "diff": diff, "own": proc is not None and s.get("proc") == proc})
    rows.sort(key=lambda r: (bool(r["diff"]), not r["own"], len(r["diff"])))
    exact = rows[0] if rows and not rows[0]["diff"] else None
    best = len(rows[0]["diff"]) if rows else 0
    near = [{k: r[k] for k in ("id", "name", "diff")} for r in rows if len(r["diff"]) == best and r["own"] == rows[0]["own"]][:3]
    return have, ({"id": exact["id"], "name": exact["name"]} if exact else None), near


def allowed(defn, state_id, idle, opts):
    out = []
    for a in defn["allowed"]:
        if state_id not in a["from"] or (a.get("option") and not opts.get(a["option"])):
            continue
        for go in a["go"]:
            out.append({"go": go, "now": idle or not a.get("onlyIdle"), "note": "from manual control (DECS shows Idle)" if a.get("onlyIdle") else ""})
    return out


# ---- procedures ----------------------------------------------------------------------------------------
def _want(want, sp):
    """(compare key, text) for a step's device target."""
    if isinstance(want, dict):
        kind, key = next(iter(want.items()))
        return (kind, sp[key]), ("loop at %g K" % sp[key] if kind == "loop" else "%g mW" % (sp[key] * 1e3))
    return want, {"open": "Open", "closed": "Closed", "on": "On", "off": "Off", "toggle": "Opens and closes"}[want]


def todo(step, snap, sp):
    """Devices that are not yet as the step needs them: [{id, have, want}]."""
    out = []
    for dev, want in step["devices"].items():
        key, text = _want(want, sp)
        if key == "toggle":
            continue
        if dev in (snap.get("heaters") or {}):
            h = snap["heaters"][dev]
            loop, power, on = h.get("setpoint") or 0, h.get("demand") or h.get("value") or 0, bool(h.get("on"))
            if key == "off":
                ok = not on and not loop
            elif key == "on":       # any loop or power will do (heaters on to warm faster)
                ok = on and bool(loop or power)
            else:
                ok = on and abs((loop if key[0] == "loop" else power) - key[1]) <= 0.02 * max(key[1], 1e-9)
            have = "Off" if not on and not loop else "loop at %g K" % loop if loop else ("%.3g W" % power if power >= 1 else "%.3g mW" % (power * 1e3)) if power else "On, no power"
        else:
            a = _actual(snap, dev)
            ok, have = a == key, a.capitalize() if a else "Unknown"
        if not ok:
            out.append({"id": dev, "have": have, "want": text})
    return out


def _value(until, snap):
    if "channels" in until:     # every one must pass: the highest for '<', the lowest for '>'
        vs = [reading(snap, c) for c in until["channels"]]
        return None if any(v is None for v in vs) else (max if until["op"] == "<" else min)(vs)
    if "minus" in until:
        a, b = (reading(snap, c) for c in until["minus"])
        return None if a is None or b is None else a - b
    return reading(snap, until["channel"])


def _met(op, v, target, tol=0.0):
    """Reached, counting anything within tol (a fraction of the target) as reached."""
    if v is None:
        return False
    return v < _slack(target, tol, -1) if op == "<" else v > _slack(target, tol, 1)


def hand_until(until, by):
    """Run by hand a step may have its own, operator-given wait (byHand): a setpoint name, or a whole wait
    (channel or channels, op, setpoint, label) that replaces the DECS one."""
    h = (until or {}).get("byHand")
    if by != "devices" or not h:
        return until
    if isinstance(h, str):
        return dict(until, setpoint=h)
    out = {k: v for k, v in until.items() if k not in UNTIL_KEYS + ("byHand",)}
    out.update(h)
    return out


def target_of(until, sp, by):
    return sp[hand_until(until, by)["setpoint"]]


def current_step(defn, snap, sp, tol=0.0):
    """(procedure, step index, 'decs' | 'devices') or (None, None, None)."""
    f = snap.get("fridge") or {}
    major, minor = (f.get("codes") or [None, None])[:2]
    if major in RUNNING:
        proc = next((p for p in defn["procedures"] if p.get("major") == major), None)
        if proc:
            hits = [i for i, s in enumerate(proc["steps"]) if minor in s["codes"]]
            if len(hits) > 1:   # same DECS stage, two waits: told apart by the direction of the condition
                m = _WAIT.match(f.get("condition") or "")
                hits = [i for i in hits if m and proc["steps"][i].get("when") == m.group(2)] or hits
            return proc, hits[0] if hits else None, "decs"
        return None, None, None
    if major != 0:
        return None, None, None
    # Run by hand: the step whose devices fit best; at a tie the first one that is not finished, or when all are
    # finished the last of them (the fridge is past every one of those).
    # A timed wait (after) does not finish a step: the fridge stays there until someone moves the next valve.
    best, n = None, 0
    for proc in defn["procedures"]:
        for i, s in enumerate(proc["steps"]):
            n += 1
            gas = [d for d in s["devices"] if d.startswith("AV-") or d in ("FP-01", "CP-01", "TP-01")]
            left = todo(s, snap, sp)
            miss = [t for t in left if t["id"] in gas]
            u = hand_until(s.get("until"), "devices")
            done = bool(u) and not u.get("stay") and "after" not in u and _met(u["op"], _value(u, snap), sp[u["setpoint"]], tol)
            key = (len(miss), len(left), done, -len(gas), -n if done else n)
            if gas and len(miss) <= 1 and (best is None or key < best[0]):
                best = (key, proc, i)
    return (best[1], best[2], "devices") if best else (None, None, None)


def _channel_of(uri):
    base = re.sub(r"\.(pressure|temperature|speed)$", "", str(uri or ""))
    for i, _, _, u in M.TEMPERATURES + M.PRESSURES:
        if base and u.rsplit(".", 1)[0] == base:
            return i
    return None


def step_states(proc, start=None):
    """Device positions after each step of a procedure; devices a step does not list keep their position."""
    have, out = dict(start or {}), []
    for s in proc["steps"]:
        have.update({d: w for d, w in s["devices"].items() if w in ("open", "closed", "on", "off")})
        out.append(dict(have))
    return out


def as_snapshot(devices):
    """A snapshot holding only device positions, for checking steps against the interlocks."""
    cap = {"open": "Open", "closed": "Closed", "on": "On", "off": "Off"}
    snap = {"valves": {}, "pumps": {}}
    for d, w in devices.items():
        snap["pumps" if w in ("on", "off") else "valves"][d] = {"actual": cap[w]}
    return snap


def violated(il, snap, sp, tol=0.0):
    """True when an interlock that depends only on the present state (when / any) is broken."""
    tests = [il["when"]] if "when" in il else il.get("any", [])
    return any(test(t, snap, sp, tol if il.get("within") else 0.0) is True for t in tests)


class StateLogic:
    """Keeps what a single snapshot cannot tell: when the wait began, from what value, the trend, and when
    each valve last moved."""

    def __init__(self, store=None):
        self.store = store
        self._key, self._since, self._base = None, None, None
        self._ring = deque(maxlen=3000)
        self._dev = {}       # device -> (position, since ms or None when not known)
        self._opened = {}    # interlock id -> True when the valve was opened while the guard failed

    # -- the log and the devices ------------------------------------------------------------------------
    def _log_changes(self, now):
        """{(device, position): time it last went there} from the log of the last day; {} without a log."""
        out = {}
        if self.store is None:
            return out
        try:
            for t, c, _, after, _ in self.store.state_changes(now - DEVICE_LOOKBACK_MS, now, 50000):   # newest first
                out.setdefault((c, str(after or "").lower()), t)
        except Exception:   # the log is a convenience here; never stop the refresh
            pass
        return out

    def _snap_at(self, t, channels):
        """The given channels as logged around time t, in snapshot form."""
        out = {"temperatures": {}}
        try:
            for ch in channels:
                rows = [v for _, v, _ in self.store.readings(ch, t - 120000, t + 60000) if v is not None]
                if rows:
                    out["temperatures"][ch] = {"value": rows[0]}
        except Exception:
            pass
        return out

    def observe(self, snap, now):
        """Note when each valve and pump took its position. Returns the positions before this snapshot.
        At the first snapshot the times come from the log; what the log does not have is taken as long ago."""
        prev, first = dict(self._dev), not self._dev
        cur = {d: _actual(snap, d) for g in ("valves", "pumps") for d in (snap.get(g) or {})}
        log = self._log_changes(now) if first else {}
        for d, a in cur.items():
            if a is None:
                continue
            old = self._dev.get(d)
            if old is None:
                t = log.get((d, a))
                self._dev[d] = (a, t if t is not None else now - DEVICE_LOOKBACK_MS if first else now)
            elif old[0] != a:
                self._dev[d] = (a, now)
        return prev, log if first else None

    def changed_at(self, dev):
        """Time the device took its present position (after observe)."""
        return (self._dev.get(dev) or (None, None))[1]

    # -- interlocks ------------------------------------------------------------------------------------
    def _opening(self, il, snap, sp, prev, log):
        """A valve that may only be opened while a guard holds (OVC-AV-01 only when warm). Stays flagged while open."""
        dev, guard = il["opening"], il["unless"]
        a, old = _actual(snap, dev), prev.get(dev)
        if a is None:
            return self._opened.get(il["id"], False)
        if a != "open":
            self._opened[il["id"]] = False
        elif old is not None and old[0] != "open":
            self._opened[il["id"]] = test(guard, snap, sp) is False        # seen opening just now
        elif old is None and log and log.get((dev, "open")) is not None:     # open when the gateway started: ask the log
            chans = [guard[k][0] for k in ("above", "below") if k in guard]
            self._opened[il["id"]] = test(guard, self._snap_at(log[(dev, "open")], chans), sp) is False
        return self._opened.get(il["id"], False)

    def _lasted(self, il, now):
        """ms since the devices in an interlock's tests last moved, i.e. since the combination formed."""
        devs = {d for t in _tests(il) for k in ("on", "off", "open", "closed") for d in ([t[k]] if isinstance(t.get(k), str) else t.get(k, []))}
        ts = [self.changed_at(d) for d in devs]
        return None if now is None or not ts or None in ts else now - max(ts)

    def interlocks(self, defn, snap, sp, tol, prev, log=None, now=None):
        out = []
        for il in defn.get("interlocks", []):
            hit = self._opening(il, snap, sp, prev, log) if "opening" in il else violated(il, snap, sp, tol)
            if hit and il.get("grace"):   # done on purpose for a moment (AV-06 shut just before CP-01 stops)
                lasted = self._lasted(il, now)
                hit = lasted is None or lasted >= sp[il["grace"]] * 1000
            if hit:
                out.append({"id": il["id"], "kind": il["kind"], "label": il["label"], "text": fill(il["text"], defn, sp)})
        return out

    # -- the wait --------------------------------------------------------------------------------------
    def _begin(self, key, now, value, wait_text, keep_ms):
        """A new wait. After a gateway restart, take its start from the log so progress does not jump back to zero."""
        first = self._key is None
        self._key, self._since, self._base = key, now, value
        self._ring.clear()
        ch = key[0]
        if not first or self.store is None or not isinstance(ch, str):
            return
        try:
            since = next((t for t, c, _, after, _ in self.store.state_changes(now - 3 * 86400000, now, 2000)
                          if c == "wait" and after == wait_text), None)
            for t, v, _ in self.store.readings(ch, now - keep_ms, now, 60000):
                if v is not None and (not self._ring or t - self._ring[-1][0] >= SAMPLE_MS):
                    self._ring.append((t, v))
            if since:
                at = [v for t, v, _ in self.store.readings(ch, since - 90000, since + 120000) if v is not None]
                self._since = since
                if at:
                    self._base = at[0]
        except Exception:   # the log is a convenience here; never stop the refresh
            pass

    def _timer(self, until, snap, sp, now, text):
        """A wait by the clock: the given minutes after a valve or pump took its position."""
        dev, target = until["after"], sp[until["setpoint"]]
        t = self.changed_at(dev)
        value = None if t is None else (now - t) / 60000
        met = value is not None and value >= target
        return {"label": until["label"], "text": text, "by": "setpoint", "channel": None, "device": dev, "op": ">", "target": target,
                "unit": "min", "value": value, "since": t, "met": met, "within": False, "stay": False, "timer": True,
                "pct": None if value is None else 1.0 if met or not target else value / target,
                "rate": None, "etaMin": None if value is None or met else round(target - value, 1), "stalled": False}

    def waiting(self, defn, snap, sp, proc, step, now, by=None, tol=0.0):
        f = snap.get("fridge") or {}
        text = (f.get("condition") or "").strip()
        until = hand_until((step or {}).get("until"), by)
        stall_ms = sp.get("stallMinutes", 30) * 60000
        m = _WAIT.match(text)
        if until and "after" in until and not m:
            return self._timer(until, snap, sp, now, text)
        if m:
            unit = {"kpa": "Pa", "mk": "K", "pa": "Pa", "k": "K", "hz": "Hz", "w": "W"}[m.group(4).lower()]
            target, op = float(m.group(3)) * _SCALE.get(m.group(4).lower(), 1), m.group(2)
            ch = _channel_of(f.get("monitored")) or ("TP-01:speed" if unit == "Hz" else (until or {}).get("channel"))
            label, by_, value = m.group(1)[:1].upper() + m.group(1)[1:], "decs", None
            value = reading(snap, ch) if ch else None
        elif text and not until:
            return {"label": text, "text": text, "by": "decs", "value": None, "target": None, "pct": None}
        elif until:
            ch = until.get("channel") or tuple(until.get("minus") or until["channels"])
            op, target = until["op"], sp[until["setpoint"]]
            unit = defn["setpoints"][until["setpoint"]]["unit"]
            label, by_, value = until["label"], "setpoint", _value(until, snap)
        else:
            return None
        key = (ch, op, target)
        if key != self._key:
            self._begin(key, now, value, text, max(TREND_MS, stall_ms))
        if value is not None and (not self._ring or now - self._ring[-1][0] >= SAMPLE_MS):
            self._ring.append((now, value))
        while self._ring and now - self._ring[0][0] > max(TREND_MS, stall_ms):
            self._ring.popleft()
        if self._base is None:
            self._base = value
        level = ch == "3CL-PG-01" and op == ">"      # a tank fills from empty, whenever the wait began
        met, exact = _met(op, value, target, tol), _met(op, value, target)
        out = {"label": label, "text": text, "by": by_, "channel": ch if isinstance(ch, str) else None, "op": op, "target": target,
               "unit": unit, "value": value, "since": self._since, "met": met, "within": met and not exact,
               "stay": bool((until or {}).get("stay")) and by_ != "decs"}
        out["pct"] = 1.0 if met else progress(value, 0.0 if level else self._base, target, op)
        out.update(trend(list(self._ring), target, op, out["pct"], now - (self._since or now), stall_ms))
        if out["stay"]:   # an aim, not an end: the fridge stays in this step
            out.update(etaMin=None, stalled=False)
        return out

    def evaluate(self, defn, overrides, snap):
        sp, opts = effective(defn, overrides)
        tol = sp.get("doneWithin", 0) / 100.0
        now = snap["generatedAt"]
        prev, log = self.observe(snap, now)
        f = snap.get("fridge") or {}
        idle = (f.get("codes") or [None])[0] == 0
        proc, i, by = current_step(defn, snap, sp, tol)
        have, state, nearest = recognise(defn, snap, sp, opts, proc["id"] if proc else None)
        step = proc["steps"][i] if proc and i is not None else None
        procs = {p["id"]: p for p in defn["procedures"]}
        wait = self.waiting(defn, snap, sp, proc, step, now, by, tol)

        def first(p2, j=0, why=None):
            return {"proc": p2["id"], "step": j, "name": p2["name"] + ": " + p2["steps"][j]["name"].lower(), "why": why}
        nxt = None
        if step and step.get("onStall") and wait and wait.get("stalled"):
            nxt = first(procs[step["onStall"]], 0, "stalled")          # mixture lost: the rest is done by hand
        elif step and i + 1 < len(proc["steps"]):
            nxt = {"proc": proc["id"], "step": i + 1, "name": proc["steps"][i + 1]["name"], "why": None}
        elif step and proc.get("then"):
            p2 = procs[proc["then"]]
            nxt = first(p2, next((j for j, s in enumerate(p2["steps"]) if s["id"] == proc.get("thenStep")), 0))
        return {
            "idle": idle, "by": by, "proc": proc["id"] if proc else None, "procName": proc["name"] if proc else None,
            "step": i, "stepName": step["name"] if step else None, "next": nxt, "waiting": wait,
            "conditions": have, "recognised": state, "nearest": [] if state else nearest,
            "allowed": allowed(defn, state["id"] if state else None, idle, opts),
            "todo": {"%s:%d" % (p["id"], j): todo(s, snap, sp) for p in defn["procedures"] for j, s in enumerate(p["steps"])},
            "interlocks": self.interlocks(defn, snap, sp, tol, prev, log, now),
            "setpoints": {k: sp[k] for k in ("tankFull", "doneWithin", "stallMinutes", "handStepMin") if k in sp},
        }


def progress(value, base, target, op):
    """0..1 from where the wait began to its target; logarithmic when a falling value spans a wide range."""
    if value is None or base is None:
        return None
    if _met(op, value, target):
        return 1.0
    if (op == ">" and base >= target) or (op == "<" and base <= target):
        return 0.0
    f = math.log if op == "<" and min(value, base, target) > 0 and base / target > 3 else float
    return max(0.0, min(0.999, (f(value) - f(base)) / (f(target) - f(base))))


def _fit(points, target, op):
    """Least-squares slope per minute (of log(value) for a falling value far above its target)."""
    log = op == "<" and target > 0 and all(v > 0 for _, v in points) and points[-1][1] / target > 3
    t0 = points[0][0]
    xs = [(t - t0) / 60000 for t, _ in points]
    ys = [math.log(v) if log else v for _, v in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0), log, xs, ys


def trend(points, target, op, pct, lasted_ms, stall_ms=30 * 60000):
    """Rate per minute over the last 10 min, minutes left at that rate, and whether it has stopped moving:
    over the whole stall window (default 30 min) it covered less than half a percent of the way."""
    out = {"rate": None, "etaMin": None, "stalled": False}
    if not points:
        return out
    end = points[-1][0]
    recent = [p for p in points if end - p[0] <= TREND_MS]
    if len(recent) < 5 or recent[-1][0] - recent[0][0] < TREND_MIN_MS:
        return out
    slope, log, _, ys = _fit(recent, target, op)
    v = points[-1][1]
    out["rate"] = slope * v if log else slope
    left = (math.log(target) if log else target) - ys[-1]
    if pct is None or pct >= 1:
        return out
    if slope and left / slope > 0:
        eta = left / slope
        out["etaMin"] = round(eta, 1) if eta < 7 * 1440 else None
    win = [p for p in points if end - p[0] <= stall_ms]
    if len(win) >= 8 and win[-1][0] - win[0][0] >= 0.9 * stall_ms and lasted_ms >= stall_ms:
        s, lg, xs, _ = _fit(win, target, op)
        ref = abs(target) if op == ">" else abs(v)
        out["stalled"] = s * xs[-1] * (1 if op == ">" else -1) < 0.005 * (1 if lg else ref)
        if out["stalled"]:
            out["etaMin"] = None
    return out
