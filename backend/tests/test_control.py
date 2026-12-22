"""Control policy, against a fake DECS link only. Nothing here opens a network connection."""
import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fridge_gateway import control as C
from fridge_gateway import states as STATES
from fridge_gateway.config import Config

MODEL = STATES.load(Path(__file__).resolve().parents[1] / "config" / "states" / "proteox-3cl.json")
V = "oi.decs.proteox.3CL_GHS.3CL_AV_%02d.state"


class FakeLink:
    """Records calls; never talks to anything."""

    def __init__(self, mode=1, refuse=None):
        self.calls, self.mode, self.refuse, self.connected = [], mode, refuse, False

    def open(self):
        self.connected = True

    def close(self):
        self.connected = False

    def call(self, uri, *args):
        if uri not in (C.CLAIM, C.RELINQUISH) + C.SESSION_READS:
            C.assert_writable(uri)
        self.calls.append((uri,) + args)
        if self.refuse and uri == self.refuse:
            raise C.ControlError("DECS refused: another_session_has_control", 502)
        return [self.mode] if uri == C.SESSION_READS[0] else [1]

    def pulse(self, uri, seconds):
        C.assert_writable(uri)
        self.calls.append(("pulse", uri, seconds))


class FakeConfig:
    def __init__(self, **control):
        self.state_model = MODEL
        self.data = {"control": C.validate(dict({"enabled": True}, **control)), "states": {"setpoints": {}, "options": {}},
                     "decsDirect": {"routerUrl": "ws://x/ws", "realm": "ucss", "credentialsFile": "x.env"}}

    def section(self, name):
        return copy.deepcopy(self.data[name])


def snap(major=0, **pos):
    """A snapshot: everything closed / off unless given, DECS idle (major 0)."""
    valves = {"AV-%02d" % n: {"actual": "Closed"} for n in range(1, 9)}
    valves["OVC-AV-01"] = {"actual": "Closed"}
    pumps = {p: {"actual": "Off"} for p in ("CP-01", "FP-01", "TP-01", "PTR-01")}
    for k, v in pos.items():
        k = k.replace("_", "-")
        (pumps if k in pumps else valves)[k] = {"actual": v}
    return {"fridge": {"codes": [major, 0], "uiState": "Idle" if major == 0 else "Warm up"}, "valves": valves, "pumps": pumps,
            "temperatures": {}, "pressures": {}, "heaters": {},
            "stateLogic": {"allowed": [{"go": "Cooldown", "now": True}, {"go": "Warm up", "now": False}]}}


class ControlTests(unittest.TestCase):
    def make(self, s=None, link=None, **cfg):
        self.s = s or snap()
        self.link = link or FakeLink()
        return C.Controller(FakeConfig(**cfg), lambda: self.s, link_factory=lambda: self.link)

    def claimed(self, **kw):
        c = self.make(**kw)
        c.claim("op")
        self.link.calls.clear()
        return c

    # -- what can ever be written ----------------------------------------------------------------
    def test_ovc_valve_has_no_setter(self):
        self.assertNotIn("OVC-AV-01", C.targets())
        self.assertFalse(any("OVC" in u for u in C.writable_uris()))
        with self.assertRaises(PermissionError):
            C.assert_writable("oi.decs.proteox.OVC_AV_01.state")
        with self.assertRaises(PermissionError):
            C.assert_writable("oi.decs.sessionmanager.claim_system_control")

    def test_writable_uris_are_the_manual_ones(self):
        u = C.writable_uris()
        for n in range(1, 9):
            self.assertIn(V % n, u)
        for x in ("oi.decs.proteox.3CL_CP_01.state", "oi.decs.proteox.3CL_FP_01.state", "oi.decs.proteox.3CL_TP.3CL_TP_01.state",
                  "oi.decs.proteox.3CL_PTR.3CL_PTR_01.state", "oi.decs.proteox.state",
                  "oi.decs.temperature_control.DRI_MIX_CL.setpoint", "oi.decs.temperature_control.DRI_MIX_CL.DRI_MIX_H.power",
                  "oi.decs.temperature_control.DRI_STL_H.power", "oi.decs.temperature_control.SRB_GGS_CL.setpoint",
                  "oi.decs.temperature_control.SRB_GGS_CL.SRB_GGS_H.power"):
            self.assertIn(x, u)
        self.assertEqual(len(u), 8 + 4 + 1 + 5)

    def test_off_by_default(self):
        self.assertFalse(C.validate({})["enabled"])
        self.assertEqual(C.validate({})["lockedDevices"], ["AV-07"])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "g.json"
            p.write_text(json.dumps({"server": {"usersFile": "u.json"}}))
            cfg = Config(p)
            self.assertFalse(cfg.section("control")["enabled"])
            with self.assertRaises(ValueError):          # not editable from the dashboard
                cfg.update({"control": {"enabled": True}})
            p.write_text(json.dumps({"control": {"enabled": True, "pulseMaxSeconds": 2}}))
            self.assertEqual(Config(p).section("control")["pulseMaxSeconds"], 2)
            p.write_text(json.dumps({"control": {"enabled": "yes"}}))
            with self.assertRaises(ValueError):
                Config(p)

    def test_control_login_file(self):
        self.assertEqual(C.validate({})["credentialsFile"], "../.private/decs_control.env")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "decs_control.env"
            with self.assertRaises(C.ControlError) as e:
                C.check_credentials(f)
            self.assertIn("create", str(e.exception))
            f.write_text("WAMP_USER=API_Controller_1\nWAMP_USER_SECRET=\n")   # the installer's template
            with self.assertRaises(C.ControlError) as e:
                C.check_credentials(f)
            self.assertIn("password is empty", str(e.exception))
            f.write_text("WAMP_USER=API_Controller_1\nWAMP_USER_SECRET=x\n")
            C.check_credentials(f)

    def test_disabled_refuses_claim(self):
        c = self.make(enabled=False)
        with self.assertRaises(C.ControlError) as e:
            c.claim("op")
        self.assertEqual(e.exception.status, 403)
        self.assertEqual(self.link.calls, [])

    # -- session ---------------------------------------------------------------------------------
    def test_claim_and_release(self):
        c = self.make()
        st = c.claim("op")
        self.assertTrue(st["claimed"])
        self.assertEqual([x[0] for x in self.link.calls], [C.SESSION_READS[0], C.CLAIM])
        with self.assertRaises(C.ControlError):
            c.claim("someone else")
        c.release("op")
        self.assertEqual(self.link.calls[-1], (C.RELINQUISH,))
        self.assertFalse(self.link.connected)
        self.assertFalse(c.status()["claimed"])

    def test_local_mode_refuses(self):
        c = self.make(link=FakeLink(mode=0))
        with self.assertRaises(C.ControlError) as e:
            c.claim("op")
        self.assertEqual(e.exception.status, 409)
        self.assertNotIn((C.CLAIM,), self.link.calls)
        self.assertFalse(self.link.connected)

    def test_decs_refusal_closes_link(self):
        c = self.make(link=FakeLink(refuse=C.CLAIM))
        with self.assertRaises(C.ControlError):
            c.claim("op")
        self.assertFalse(self.link.connected)
        self.assertFalse(c.status()["claimed"])

    def test_idle_timeout_releases(self):
        now = [1000.0]
        c = C.Controller(FakeConfig(idleMinutes=1), lambda: snap(), link_factory=lambda: self.link, clock=lambda: now[0])
        self.link = FakeLink()
        c.link_factory = lambda: self.link
        c.claim("op")
        now[0] += 30
        c.tick()
        self.assertTrue(c.status()["claimed"])
        now[0] += 31
        c.tick()
        self.assertFalse(c.status()["claimed"])
        self.assertEqual(self.link.calls[-1], (C.RELINQUISH,))

    def test_commands_need_claim(self):
        c = self.make()
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-02", "action": "open"})
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(self.link.calls, [])

    # -- valves ----------------------------------------------------------------------------------
    def test_open_close(self):
        c = self.claimed()
        c.command("op", {"device": "AV-03", "action": "open"})
        c.command("op", {"device": "AV-03", "action": "close"})
        self.assertEqual(self.link.calls, [(V % 3, 1), (V % 3, 0)])

    def test_locked_and_ovc(self):
        c = self.claimed()
        for dev in ("AV-07", "OVC-AV-01"):
            for action in ("open", "close", "pulse"):
                with self.assertRaises(C.ControlError) as e:
                    c.command("op", {"device": dev, "action": action, "seconds": 1})
                self.assertEqual(e.exception.status, 403)
        self.assertEqual(self.link.calls, [])
        self.assertEqual(c.status()["locked"], ["AV-07", "OVC-AV-01"])

    def test_ovc_cannot_be_unlocked(self):
        c = self.claimed(lockedDevices=[])
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "OVC-AV-01", "action": "open"})
        self.assertEqual(self.link.calls, [])

    def test_pulse(self):
        c = self.claimed()
        out = c.command("op", {"device": "AV-02", "action": "pulse", "seconds": 1.5})
        self.assertEqual(self.link.calls, [("pulse", V % 2, 1.5)])
        self.assertEqual(out["seconds"], 1.5)

    def test_pulse_limits(self):
        c = self.claimed()
        for sec in (0, 0.05, 5.1, "2", True, None):
            with self.assertRaises(C.ControlError):
                c.command("op", {"device": "AV-02", "action": "pulse", "seconds": sec})
        self.s = snap(AV_02="Open")
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-02", "action": "pulse", "seconds": 1})
        self.assertIn("closed valve", str(e.exception))
        self.assertEqual(self.link.calls, [])

    def test_one_command_at_a_time(self):
        c = self.claimed()
        started, go = threading.Event(), threading.Event()

        def slow(uri, seconds):
            started.set()
            go.wait(5)
        self.link.pulse = slow
        t = threading.Thread(target=c.command, args=("op", {"device": "AV-02", "action": "pulse", "seconds": 1}))
        t.start()
        started.wait(5)
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-03", "action": "open"})
        self.assertIn("still running", str(e.exception))
        self.assertTrue(c.status()["busy"])
        c.tick()                                     # never releases mid-pulse
        self.assertTrue(c.status()["claimed"])
        go.set()
        t.join(5)
        self.assertFalse(c.status()["busy"])

    def test_decs_must_be_idle_for_devices(self):
        c = self.claimed(s=snap(major=8000))
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-02", "action": "close"})
        self.assertIn("Manual", str(e.exception))
        self.s = snap()
        self.s["fridge"] = {}
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "AV-02", "action": "close"})
        self.assertEqual(self.link.calls, [])

    # -- interlocks ------------------------------------------------------------------------------
    def test_interlock_needs_confirm(self):
        c = self.claimed(s=snap(TP_01="On", FP_01="On", AV_02="Open"))
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-02", "action": "close"})
        self.assertTrue(e.exception.extra["needsConfirm"])
        self.assertEqual([i["id"] for i in e.exception.extra["interlocks"]], ["tpNoBacking"])
        self.assertEqual(self.link.calls, [])
        c.command("op", {"device": "AV-02", "action": "close", "confirm": True})
        self.assertEqual(self.link.calls, [(V % 2, 0)])

    def test_existing_interlock_does_not_block_other_moves(self):
        c = self.claimed(s=snap(TP_01="On", FP_01="Off", AV_02="Open"))   # already broken: not this command's doing
        c.command("op", {"device": "AV-03", "action": "open"})
        self.assertEqual(self.link.calls, [(V % 3, 1)])

    def test_compressor_deadhead(self):
        c = self.claimed(s=snap(CP_01="On", AV_06="Open"))
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-06", "action": "close"})
        self.assertEqual([i["id"] for i in e.exception.extra["interlocks"]], ["cpDeadhead"])

    # -- pumps, heaters, fridge ------------------------------------------------------------------
    def test_pumps(self):
        c = self.claimed()
        c.command("op", {"device": "PTR-01", "action": "on"})
        c.command("op", {"device": "CP-01", "action": "off"})
        self.assertEqual(self.link.calls, [("oi.decs.proteox.3CL_PTR.3CL_PTR_01.state", 1), ("oi.decs.proteox.3CL_CP_01.state", 0)])
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "CP-01", "action": "open"})

    def test_heaters(self):
        c = self.claimed()
        T = "oi.decs.temperature_control."
        c.command("op", {"device": "DRI-STL-H", "action": "power", "value": 0.5})
        c.command("op", {"device": "DRI-MIX-H", "action": "loop", "value": 40})
        c.command("op", {"device": "DRI-MIX-H", "action": "off"})
        self.assertEqual(self.link.calls, [
            (T + "DRI_STL_H.power", 0.5, True),
            (T + "DRI_MIX_CL.setpoint", 40.0, 1),
            (T + "DRI_MIX_CL.setpoint", 0.0, 0), (T + "DRI_MIX_CL.DRI_MIX_H.power", 0.0, False)])
        for body in ({"device": "DRI-STL-H", "action": "power", "value": 2},
                     {"device": "DRI-STL-H", "action": "loop", "value": 4},
                     {"device": "DRI-MIX-H", "action": "loop", "value": 300},
                     {"device": "SRB-GGS-H", "action": "power", "value": -1}):
            with self.assertRaises(C.ControlError):
                c.command("op", body)

    def test_fridge_state_follows_table_61(self):
        c = self.claimed(s=snap(major=0))
        c.command("op", {"device": "fridge", "action": "state", "value": "Cooldown"})
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "fridge", "action": "state", "value": "Warm up"})   # not 'now'
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "fridge", "action": "state", "value": "Self destruct"})
        self.s = snap(major=8000)
        c.command("op", {"device": "fridge", "action": "state", "value": "Manual"})        # stopping is always allowed
        self.assertEqual(self.link.calls, [("oi.decs.proteox.state", 1000), ("oi.decs.proteox.state", 0)])

    def test_read_back_after_command(self):
        c = self.claimed()
        got, done = [], threading.Event()
        self.link.read = lambda uri: [1000, 0, 2, 0, 1, True, 1]
        c.follow_delays = (0.0, 0.01)
        c.on_record = lambda uri, item: (got.append((uri, item["record"][4])), len(got) == 2 and done.set())
        c.command("op", {"device": "AV-03", "action": "open"})
        self.assertTrue(done.wait(5))
        self.assertEqual(got, [(V % 3, 1), (V % 3, 1)])

    def test_not_authorized_hint(self):
        c = self.claimed()
        def refuse(uri, *a):
            raise C.ControlError("DECS refused: wamp.error.not_authorized", 502)
        self.link.call = refuse
        with self.assertRaises(C.ControlError) as e:
            c.command("op", {"device": "AV-03", "action": "open"})
        self.assertIn("claim again", str(e.exception))

    def test_audit(self):
        class Store:
            rows = []

            def add_control(self, *row):
                self.rows.append(row)
        c = self.make()
        c.store = Store()
        c.claim("op")
        with self.assertRaises(C.ControlError):
            c.command("op", {"device": "AV-07", "action": "open"})
        c.command("op", {"device": "AV-02", "action": "open"})
        oks = [(r[2], r[3], r[5]) for r in Store.rows]
        self.assertEqual(oks, [("session", "claim", True), ("AV-07", "open", False), ("AV-02", "open", True)])


class WampPulseTests(unittest.TestCase):
    """The pulse coroutine itself, with a fake session object (no network)."""

    def run_pulse(self, fail_open=False):
        import asyncio
        link = C.WampLink("ws://unused/ws", "ucss", "unused")
        calls = []

        async def fake_call(uri, *args):
            calls.append((uri,) + args)
            if fail_open and args == (1,):
                raise RuntimeError("timeout")
        link._call = fake_call
        t0 = time.monotonic()
        try:
            asyncio.run(link._pulse(V % 2, 0.2))
        except RuntimeError:
            pass
        return calls, time.monotonic() - t0

    def test_open_wait_close(self):
        calls, took = self.run_pulse()
        self.assertEqual(calls, [(V % 2, 1), (V % 2, 0)])
        self.assertGreaterEqual(took, 0.19)

    def test_closes_even_when_open_fails(self):
        calls, _ = self.run_pulse(fail_open=True)
        self.assertEqual(calls[-1], (V % 2, 0))


if __name__ == "__main__":
    unittest.main()
