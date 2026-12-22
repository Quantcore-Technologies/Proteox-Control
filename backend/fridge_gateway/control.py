"""Fridge control: the only module in this service that may change the fridge.

Off unless ``control.enabled`` is true in gateway.json (it cannot be switched on from the dashboard).
The read-only poller (decs_direct.py) is untouched: control uses its own WAMP session, opened only
while a logged-in user holds control, and relinquished on release, after ``idleMinutes`` without a
command, or when the service stops.

What it can do (manual MAN-NS-0002 rev H, Appendix D "Components APIs"):
  * automatic valves AV-01..AV-08: open / close (hybrid ``.state`` with [1|0]); pulse = open, wait,
    close, timed here (the manual's 5.8 "Pulse opening of closed automatic valves" is a GUI mode;
    the API has no pulse endpoint). Pulse only from closed, at most ``pulseMaxSeconds``.
  * pumps CP-01, FP-01, TP-01 and PTR-01: on / off (``.state`` [1|0]).
  * heaters: power ([power_W, output_enabled]) and, for the MXC and sorb, the loop
    ([setpoint_K, mode], mode 1 = closed loop).
  * the fridge state (``oi.decs.proteox.state`` [demanded_state], Table 73), only to a state that
    Table 61 allows now; Manual (0, stop the automation) is always allowed.

Never: OVC-AV-01 (no setter is ever built for it) and any device in ``lockedDevices`` (AV-07 by
default). Device commands need DECS in IDLE (manual control). A command that would make an
interlock combination (config/states) is refused unless the caller confirms it. Every command is
written to the SQLite log (control_log) with the user who sent it.
"""
import asyncio
import copy
import logging
import threading
import time
from pathlib import Path

from . import mapping
from . import states as STATES

log = logging.getLogger("fridge_gateway.control")

NEVER = frozenset({"OVC-AV-01"})                       # not configurable
CLAIM = "oi.decs.sessionmanager.claim_system_control"
RELINQUISH = "oi.decs.sessionmanager.relinquish_system_control"
SESSION_READS = ("oi.decs.sessionmanager.system_control_mode", "oi.decs.sessionmanager.system_controller",
                 "oi.decs.sessionmanager.my_identity")
# Table 73 (OiProteoxDemandedState) by the names Table 61 uses.
DEMANDED = {"Manual": 0, "Idle": 0, "Cooldown": 1000, "Condense": 4000, "Circulate": 5000, "Warm up": 8000}
LOOP_CLOSED, LOOP_OPEN = 1, 0

DEFAULTS = {
    "enabled": False,
    # KEY=VALUE file with WAMP_USER / WAMP_USER_SECRET, relative to config/. The manual (p.399) asks programs to
    # use API_Controller_1, never Admin_Controller; the installer writes this file with that user and no password.
    # null = use the read-only decsDirect login instead.
    "credentialsFile": "../.private/decs_control.env",
    "lockedDevices": ["AV-07"],
    "pulseMaxSeconds": 5.0,
    "idleMinutes": 10,
    "callTimeoutSeconds": 6,
    "heaterMaxW": {"DRI-MIX-H": 1.0, "DRI-STL-H": 1.0, "SRB-GGS-H": 5.0},
    "loopMaxK": {"DRI-MIX-H": 45.0, "SRB-GGS-H": 80.0},
}


class ControlError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def validate(cfg):
    """The control section of gateway.json, with defaults filled in."""
    out = copy.deepcopy(DEFAULTS)
    for k, v in (cfg or {}).items():
        if k not in DEFAULTS:
            raise ValueError("control.%s is not a setting" % k)
        out[k] = dict(DEFAULTS[k], **v) if isinstance(DEFAULTS[k], dict) and isinstance(v, dict) else v
    if type(out["enabled"]) is not bool:
        raise ValueError("control.enabled must be true or false")
    if out["credentialsFile"] is not None and not (isinstance(out["credentialsFile"], str) and out["credentialsFile"].strip()):
        raise ValueError("control.credentialsFile must be a file path or null")
    if not isinstance(out["lockedDevices"], list) or not all(isinstance(d, str) for d in out["lockedDevices"]):
        raise ValueError("control.lockedDevices must be a list of device ids")
    for k, lo, hi in (("pulseMaxSeconds", 0.1, 10), ("idleMinutes", 1, 240), ("callTimeoutSeconds", 1, 30)):
        if type(out[k]) not in (int, float) or not lo <= out[k] <= hi:
            raise ValueError("control.%s must be %g to %g" % (k, lo, hi))
    for k in ("heaterMaxW", "loopMaxK"):
        if not all(type(v) in (int, float) and v >= 0 for v in out[k].values()):
            raise ValueError("control.%s values must be numbers >= 0" % k)
    return out


def check_credentials(path):
    """A clear refusal when the control login file is missing or has no password (names only, never values)."""
    from .decs_direct import read_credentials
    p = Path(path)
    if not p.is_file():
        raise ControlError("No control login: create %s with WAMP_USER=API_Controller_1 and WAMP_USER_SECRET=<password>, "
                           "then restart the FridgeGateway service" % p, 503)
    try:
        read_credentials(p)
    except (OSError, RuntimeError):
        raise ControlError("The control login %s needs WAMP_USER and WAMP_USER_SECRET (the password is empty?). "
                           "Fill it in and restart the FridgeGateway service" % p.name, 503) from None


def targets():
    """device id -> what can be set on it. Built from the endpoint table; OVC-AV-01 is left out."""
    out = {}
    for i, base in mapping.VALVES:
        if i not in NEVER:
            out[i] = {"kind": "valve", "uri": base + ".state"}
    for i, label, base, *_ in mapping.PUMPS:
        out[i] = {"kind": "pump", "uri": base + ".state", "label": label}
    for i, label, _, power, loop in mapping.HEATERS:
        out[i] = {"kind": "heater", "uri": power, "loop": loop, "label": label}
    out["fridge"] = {"kind": "fridge", "uri": mapping.FRIDGE_URIS["state"]}
    return out


def writable_uris():
    uris = {t["uri"] for t in targets().values()} | {t["loop"] for t in targets().values() if t.get("loop")}
    return frozenset(u for u in uris if u)


def assert_writable(uri):
    if uri not in writable_uris() or "OVC_AV" in uri:
        raise PermissionError("not a writable DECS URI: %s" % uri)
    return uri


# ---- the WAMP side ------------------------------------------------------------------------------
class WampLink:
    """One controlling WAMP session, alive between open() and close()."""

    def __init__(self, router_url, realm, credentials_file, timeout=6):
        self.router_url, self.realm, self.credentials_file, self.timeout = router_url, realm, credentials_file, timeout
        self._loop = self._session = self._thread = self._done = None
        self._ready = threading.Event()
        self.error = None

    @property
    def connected(self):
        return self._session is not None and self._thread is not None and self._thread.is_alive()

    def open(self, timeout=25):
        from .decs_direct import _run_session, available, read_credentials
        if not available():
            raise ControlError("autobahn is not installed", 503)
        user, secret = read_credentials(self.credentials_file)
        from autobahn.asyncio.wamp import ApplicationSession
        from autobahn.wamp import auth
        link = self

        class ControlSession(ApplicationSession):
            def onConnect(self):
                self.join(self.config.realm, ["wampcra"], user)

            def onChallenge(self, challenge):
                if challenge.method != "wampcra":
                    raise RuntimeError("unsupported authentication method")
                key = secret
                if "salt" in challenge.extra:
                    key = auth.derive_key(secret, challenge.extra["salt"], challenge.extra["iterations"], challenge.extra["keylen"])
                return auth.compute_wcs(key, challenge.extra["challenge"])

            async def onJoin(self, details):
                link._done = asyncio.Event()
                link._session = self
                link._ready.set()
                try:
                    await link._done.wait()
                finally:
                    link._session = None
                    try:
                        self.leave()
                    except Exception:
                        asyncio.get_event_loop().stop()

            def onLeave(self, details):
                link._session = None
                self.disconnect()

            def onDisconnect(self):
                link._session = None
                try:
                    asyncio.get_event_loop().stop()
                except RuntimeError:
                    pass

        def run():
            try:
                _run_session(self.router_url, self.realm, ControlSession, 15, on_loop=lambda lp: setattr(self, "_loop", lp))
            except Exception as exc:
                self.error = type(exc).__name__
            finally:
                self._session = None
                self._ready.set()
        self._ready.clear()
        self._thread = threading.Thread(target=run, name="decs-control", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout) or self._session is None:
            self.close()
            raise ControlError("could not log in to DECS for control (%s)" % (self.error or "timed out"), 502)

    def _run(self, coro, timeout):
        if not self.connected or self._loop is None:
            raise ControlError("the control session to DECS is not connected", 502)
        try:
            return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)
        except ControlError:
            raise
        except Exception as exc:
            raise ControlError("DECS refused: %s" % (getattr(exc, "error", None) or type(exc).__name__), 502)

    async def _call(self, uri, *args):
        from autobahn.wamp.types import CallResult
        r = await asyncio.wait_for(self._session.call(uri, *args), self.timeout)
        return list(r.results) if isinstance(r, CallResult) else r

    def call(self, uri, *args):
        if uri not in (CLAIM, RELINQUISH) + SESSION_READS:
            assert_writable(uri)
        return self._run(self._call(uri, *args), self.timeout + 2)

    async def _read(self, uri):
        from autobahn.wamp.types import CallResult
        r = await asyncio.wait_for(self._session.call(uri), self.timeout)   # a hybrid with no arguments is its getter
        return list(r.results) if isinstance(r, CallResult) else [r]        # same record shape as decs_direct

    def read(self, uri):
        """Read back a device after a command, on the control session (no arguments = get)."""
        assert_writable(uri)
        return self._run(self._read(uri), self.timeout + 2)

    async def _pulse(self, uri, seconds):
        try:
            await self._call(uri, 1)
            await asyncio.sleep(seconds)
        finally:
            # Always close, even when the open call failed or timed out (it may still have opened the valve;
            # closing a closed valve does nothing). This runs on the session's loop, so it still happens if the
            # HTTP request that asked for the pulse has given up.
            await self._call(uri, 0)

    def pulse(self, uri, seconds):
        assert_writable(uri)
        return self._run(self._pulse(uri, seconds), seconds + 2 * self.timeout + 4)

    def close(self):
        loop, done = self._loop, self._done
        if loop and done and loop.is_running():
            loop.call_soon_threadsafe(done.set)
        if self._thread:
            self._thread.join(10)
            if self._thread.is_alive() and loop and loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
                self._thread.join(5)
        self._thread = self._session = None


# ---- the policy -----------------------------------------------------------------------------------
def _with(snap, changes):
    """A copy of the snapshot's valves and pumps with some positions changed ({id: 'Open'|...})."""
    s = {"valves": copy.deepcopy((snap or {}).get("valves") or {}), "pumps": copy.deepcopy((snap or {}).get("pumps") or {})}
    for dev, actual in changes.items():
        s["pumps" if actual in ("On", "Off") else "valves"].setdefault(dev, {})["actual"] = actual
    s["temperatures"], s["pressures"], s["heaters"] = (snap or {}).get("temperatures") or {}, (snap or {}).get("pressures") or {}, (snap or {}).get("heaters") or {}
    return s


class Controller:
    """Holds control for one user at a time and turns commands into DECS calls."""

    def __init__(self, config, snapshot, store=None, link_factory=None, clock=time.time):
        self.config, self.snapshot, self.store, self.clock = config, snapshot, store, clock
        self.link_factory = link_factory or self._wamp
        self.link = None
        self.owner, self.since, self.last = None, None, None
        self.recent = []
        self.on_record = None              # gateway hook: (uri, item) after a read-back, so the page updates at once
        self.follow_delays = (0.3, 1.0, 2.5, 5.0)
        self._lock = threading.RLock()     # owner / link
        self._cmd = threading.Lock()       # one command at a time (a pulse holds it while the valve is open)

    def cfg(self):
        return validate(self.config.section("control"))

    def _wamp(self):
        c, d = self.cfg(), self.config.section("decsDirect")
        creds = self.config.resolve(c["credentialsFile"] or d["credentialsFile"])
        check_credentials(creds)
        return WampLink(d["routerUrl"], d["realm"], str(creds), c["callTimeoutSeconds"])

    def locked(self):
        return sorted(NEVER | set(self.cfg()["lockedDevices"]))

    # -- status ----------------------------------------------------------------------------------
    def status(self):
        c = self.cfg()
        with self._lock:
            left = None if not self.owner else max(0, c["idleMinutes"] * 60 - (self.clock() - self.last))
            return {"enabled": c["enabled"], "claimed": bool(self.owner), "owner": self.owner, "since": self.since,
                    "idleMinutes": c["idleMinutes"], "idleLeftSeconds": left,
                    "connected": bool(self.link and self.link.connected), "busy": self._cmd.locked(),
                    "locked": self.locked(), "pulseMaxSeconds": c["pulseMaxSeconds"],
                    "heaterMaxW": c["heaterMaxW"], "loopMaxK": c["loopMaxK"],
                    "devices": sorted(k for k in targets() if k != "fridge"), "recent": list(self.recent[-20:])}

    def _audit(self, user, device, action, value, ok, detail):
        now = int(self.clock() * 1000)
        row = {"t": now, "user": user, "device": device, "action": action, "value": value, "ok": ok, "detail": detail}
        self.recent = (self.recent + [row])[-50:]
        (log.info if ok else log.warning)("control %s: %s %s %s -> %s %s", user, device, action, value, "ok" if ok else "refused", detail)
        if self.store is not None and hasattr(self.store, "add_control"):
            try:
                self.store.add_control(now, user, device, action, None if value is None else str(value), ok, detail)
            except Exception:
                log.exception("control log write failed")

    # -- claim / release -------------------------------------------------------------------------
    def claim(self, user):
        if not self.cfg()["enabled"]:
            raise ControlError("Control is switched off on this gateway (control.enabled in gateway.json)", 403)
        with self._lock:
            if self.owner and self.owner != user:
                raise ControlError("%s holds control on this gateway" % self.owner, 409)
            if self.owner == user and self.link and self.link.connected:
                self.last = self.clock()
                return self.status()
            link = self.link_factory()
            link.open()
            try:
                mode = link.call(SESSION_READS[0])
                if (mode[0] if isinstance(mode, list) and mode else mode) != 1:
                    raise ControlError("DECS is in Local mode: control can only be claimed in Remote mode", 409)
                ident = link.call(CLAIM)
            except ControlError as exc:
                link.close()
                self._audit(user, "session", "claim", None, False, str(exc))
                raise ControlError("DECS did not give control: %s" % exc, exc.status if exc.status != 502 else 409)
            self.link, self.owner, self.since, self.last = link, user, int(self.clock() * 1000), self.clock()
            self._audit(user, "session", "claim", None, True, str(ident))
            return self.status()

    def release(self, user=None, why="released"):
        with self._lock:
            if not self.owner:
                return self.status()
            if user and user != self.owner:
                raise ControlError("%s holds control" % self.owner, 409)
        # Let a running command (a pulse waiting to close its valve) finish before the session goes.
        got = self._cmd.acquire(timeout=self.cfg()["pulseMaxSeconds"] + 3 * self.cfg()["callTimeoutSeconds"] + 5)
        try:
            with self._lock:
                if not self.owner:
                    return self.status()
                link, owner = self.link, self.owner
                self.link = self.owner = self.since = self.last = None
                detail = why if got else why + " (a command was still running)"
                try:
                    if link and link.connected:
                        link.call(RELINQUISH)
                except ControlError as exc:
                    detail = "%s; relinquish: %s" % (detail, exc)
                finally:
                    if link:
                        link.close()
                self._audit(owner, "session", "release", None, True, detail)
                return self.status()
        finally:
            if got:
                self._cmd.release()

    def tick(self):
        """Called every refresh: give control back after idleMinutes without a command, or when DECS dropped it."""
        with self._lock:
            owner, idle = self.owner, self.owner and self.clock() - self.last > self.cfg()["idleMinutes"] * 60
            lost = self.owner and not (self.link and self.link.connected)
        if owner and not self._cmd.locked() and (idle or lost):
            self.release(why="idle timeout" if idle else "DECS session lost")

    def shutdown(self):
        try:
            self.release(why="gateway stopping")
        except Exception:
            log.exception("release on shutdown failed")

    # -- commands --------------------------------------------------------------------------------
    def command(self, user, body):
        device, action = str(body.get("device") or ""), str(body.get("action") or "")
        try:
            if not self._cmd.acquire(blocking=False):
                raise ControlError("Another command is still running", 409)
            try:
                out = self._command(user, device, action, body)
            finally:
                self._cmd.release()
        except ControlError as exc:
            if "not_authorized" in str(exc):
                exc.args = (str(exc) + ". DECS no longer gives this session control (taken on the DECS screen?): "
                            "Relinquish and claim again.",)
            self._audit(user, device, action, body.get("value", body.get("seconds")), False, str(exc))
            raise
        self._follow(device)
        self._audit(user, device, action, body.get("value", body.get("seconds")), True, out.get("detail", ""))
        return out

    def _follow(self, device):
        """Read the device back a few times after a command and hand each record to the gateway, so the page
        shows the new state within about a second instead of after the next poll cycles."""
        t = targets().get(device)
        if not t or self.on_record is None:
            return
        uris = [u for u in (t["uri"], t.get("loop")) if u]

        def run():
            last = 0.0
            for d in self.follow_delays:
                time.sleep(max(0.0, d - last))
                last = d
                link = self.link
                if not link or not link.connected:
                    return
                for uri in uris:
                    try:
                        rec = link.read(uri)
                    except Exception:      # a read-back is only a shortcut; the poller still catches up
                        continue
                    try:
                        self.on_record(uri, {"record": rec, "receivedAt": int(time.time() * 1000), "via": "control"})
                    except Exception:
                        log.exception("read-back hook failed")
        threading.Thread(target=run, name="control-follow", daemon=True).start()

    def _command(self, user, device, action, body):
        c = self.cfg()
        if not c["enabled"]:
            raise ControlError("Control is switched off on this gateway", 403)
        if device in NEVER or device in c["lockedDevices"]:
            raise ControlError("%s is locked on this gateway: the software never operates it" % device, 403)
        t = targets().get(device)
        if not t:
            raise ControlError("unknown device %s" % device, 404)
        with self._lock:
            if self.owner != user or not self.link or not self.link.connected:
                raise ControlError("Claim control first", 409)
            self.last = self.clock()
            link = self.link
        snap = self.snapshot() or {}
        major = ((snap.get("fridge") or {}).get("codes") or [None])[0]
        if t["kind"] != "fridge" and major != 0:
            raise ControlError("DECS is running %s: switch the fridge to Manual before operating devices directly"
                               % ((snap.get("fridge") or {}).get("uiState") or "a procedure"), 409)

        if t["kind"] == "valve":
            cur = ((snap.get("valves") or {}).get(device) or {}).get("actual")
            if action in ("open", "close"):
                self._interlocks(snap, {device: "Open" if action == "open" else "Closed"}, body)
                r = link.call(t["uri"], 1 if action == "open" else 0)
                return {"device": device, "action": action, "result": r, "detail": action}
            if action == "pulse":
                sec = body.get("seconds")
                if type(sec) not in (int, float) or not 0.1 <= sec <= c["pulseMaxSeconds"]:
                    raise ControlError("pulse seconds must be 0.1 to %g" % c["pulseMaxSeconds"])
                if cur != "Closed":
                    raise ControlError("pulse needs a closed valve (%s is %s)" % (device, cur or "unknown"), 409)
                self._interlocks(snap, {device: "Open"}, body)
                t0 = time.monotonic()
                try:
                    link.pulse(t["uri"], float(sec))
                finally:
                    self.last = self.clock()
                took = time.monotonic() - t0
                return {"device": device, "action": "pulse", "seconds": sec, "detail": "open %.1f s (call to call %.2f s)" % (sec, took)}
            raise ControlError("valve actions: open, close, pulse")

        if t["kind"] == "pump":
            if action not in ("on", "off"):
                raise ControlError("pump actions: on, off")
            self._interlocks(snap, {device: "On" if action == "on" else "Off"}, body)
            r = link.call(t["uri"], 1 if action == "on" else 0)
            return {"device": device, "action": action, "result": r, "detail": action}

        if t["kind"] == "heater":
            if action == "power":
                w, cap = body.get("value"), c["heaterMaxW"].get(device, 0)
                if type(w) not in (int, float) or not 0 <= w <= cap:
                    raise ControlError("%s power must be 0 to %g W" % (device, cap))
                if t.get("loop"):    # the loop would fight a fixed power: open it first
                    link.call(t["loop"], 0.0, LOOP_OPEN)
                r = link.call(t["uri"], float(w), True)
                return {"device": device, "action": "power", "value": w, "result": r, "detail": "%g W" % w}
            if action == "loop":
                if not t.get("loop"):
                    raise ControlError("%s has no control loop: set its power" % device)
                k, cap = body.get("value"), c["loopMaxK"].get(device, 0)
                if type(k) not in (int, float) or not 0 < k <= cap:
                    raise ControlError("%s loop setpoint must be above 0 and at most %g K" % (device, cap))
                r = link.call(t["loop"], float(k), LOOP_CLOSED)
                return {"device": device, "action": "loop", "value": k, "result": r, "detail": "loop %g K" % k}
            if action == "off":
                if t.get("loop"):
                    link.call(t["loop"], 0.0, LOOP_OPEN)
                r = link.call(t["uri"], 0.0, False)
                return {"device": device, "action": "off", "result": r, "detail": "off"}
            raise ControlError("heater actions: power, loop, off")

        # the fridge state
        if action != "state" or body.get("value") not in DEMANDED:
            raise ControlError("fridge: action state, value one of %s" % ", ".join(DEMANDED))
        go = body["value"]
        if DEMANDED[go] != 0:
            allowed = [a["go"] for a in ((snap.get("stateLogic") or {}).get("allowed") or []) if a.get("now")]
            if go not in allowed:
                raise ControlError("%s is not allowed from the present state (Table 61 allows: %s)" % (go, ", ".join(allowed) or "nothing"), 409)
        r = link.call(t["uri"], DEMANDED[go])
        return {"device": "fridge", "action": "state", "value": go, "result": r, "detail": "%s (%d)" % (go, DEMANDED[go])}

    def _interlocks(self, snap, change, body):
        """Refuse a change that makes an interlock combination, unless the caller confirms it."""
        model = getattr(self.config, "state_model", None)
        if not model:
            return
        sp, _ = STATES.effective(model, self.config.section("states"))
        before, after = _with(snap, {}), _with(snap, change)
        hits = [il for il in model.get("interlocks", []) if il.get("kind") == "interlock" and "opening" not in il
                and STATES.violated(il, after, sp) and not STATES.violated(il, before, sp)]
        if hits and body.get("confirm") is not True:
            raise ControlError("This makes an interlock combination", 409, needsConfirm=True,
                               interlocks=[{"id": il["id"], "label": il["label"], "text": STATES.fill(il["text"], model, sp)} for il in hits])
