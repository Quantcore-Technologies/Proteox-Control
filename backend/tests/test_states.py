"""State logic against the manual's tables and what DECS did on this fridge (15 and 21 December 2026)."""
import json
import tempfile
import unittest
from pathlib import Path

from fridge_gateway import states as S
from fridge_gateway.config import Config

ROOT = Path(__file__).resolve().parents[1]
DEFN = S.load(ROOT / "config" / "states" / "proteox-3cl.json")
MIN = 60000


def snap(codes=(0, 0), wait="", monitored=None, open_=(), on=(), P=None, T=None, heat=None, tp=0.0, t=10 ** 9):
    P = dict({"3CL-PG-01": 11.0, "3CL-PG-02": 3.0, "3CL-PG-03": 490.0, "3CL-PG-04": 49000.0, "3CL-PG-05": 49000.0,
              "3CL-PG-06": 45000.0, "OVC-PG-01": 0.04}, **(P or {}))
    T = dict({"DRI-PT2-S": 3.75, "DRI-MIX-S": 0.024, "SRB-GGS-S": 4.87}, **(T or {}))
    heat = heat or {}
    valves = ["AV-0%d" % n for n in range(1, 9)] + ["OVC-AV-01"]
    r = lambda v: {"value": v, "stale": False}
    return {"generatedAt": t, "fridge": {"codes": list(codes), "condition": wait, "monitored": monitored},
            "temperatures": {k: r(v) for k, v in T.items()}, "pressures": {k: r(v) for k, v in P.items()},
            "valves": {v: {"actual": "Open" if v in open_ else "Closed"} for v in valves},
            "pumps": {**{p: {"actual": "On" if p in on else "Off"} for p in ("CP-01", "FP-01", "PTR-01")},
                      "TP-01": {"actual": "On" if "TP-01" in on else "Off", "speed": r(tp)}},
            "heaters": {h: {"value": heat.get(h, (0, 0))[1], "demand": heat.get(h, (0, 0))[1], "setpoint": heat.get(h, (0, 0))[0],
                            "on": h in heat, "stale": False} for h in ("DRI-MIX-H", "DRI-STL-H", "SRB-GGS-H")}}


COLLECT = dict(open_=("AV-01", "AV-02", "AV-05", "AV-06", "AV-08"), on=("PTR-01", "FP-01", "CP-01"),
               T={"DRI-PT2-S": 4.29, "DRI-MIX-S": 1.4, "SRB-GGS-S": 9.35}, heat={"DRI-MIX-H": (10.0, 0.987), "DRI-STL-H": (None, 0.05)})


def run(s, logic=None, over=None):
    return (logic or S.StateLogic()).evaluate(DEFN, over or {}, s)


class TableTests(unittest.TestCase):
    def test_table_60_rows(self):
        """Columns with a T per row, read from the manual page independently of the JSON (1 = Idle And Warming)."""
        R = lambda a, b: set(range(a, b + 1))
        rows = {"ptrOn": R(7, 23), "fpOn": R(10, 21) | {23}, "cpOn": {10, 11, 13, 15, 17, 19, 20, 21, 22, 23}, "tpOn": R(11, 14) | {21, 23},
                "ovcEvacuated": {3} | R(6, 23), "mixCondensed": R(11, 14) | {21}, "pt2Cold": R(8, 21), "mcCold": R(10, 14) | {21},
                "ovcOpen": R(4, 8), "highTemp": R(15, 18), "trapBypassed": {13, 14, 17, 18, 21}, "ovcVented": {2, 4}, "emptyTrap": {21},
                "precoolOn": {22}, "precoolEmpty": {23}, "mcPrecooled": R(8, 18) | {20, 21}, "sorbCold": R(8, 21)}
        self.assertEqual(len(DEFN["states"]), 23)
        self.assertEqual([c["id"] for c in DEFN["conditions"]], list(rows))
        for c, cols in rows.items():
            self.assertEqual({i + 1 for i, s in enumerate(DEFN["states"]) if c in s["true"]}, cols, c)

    def test_every_state_is_recognised_from_its_own_conditions(self):
        by = {s["id"]: s for s in DEFN["states"]}
        self.assertEqual({f for a in DEFN["allowed"] for f in a["from"]}, set(by) | {None})

    def test_circulating_by_hand(self):
        s = snap(open_=("AV-01", "AV-02", "AV-03", "AV-04", "AV-05", "AV-07"), on=("PTR-01", "FP-01", "TP-01"), tp=819.0)
        o = run(s)
        self.assertEqual(o["recognised"]["id"], "circComp")
        self.assertEqual((o["proc"], o["stepName"], o["by"]), ("circulate", "Circulating, compressor bypassed", "devices"))
        self.assertEqual({a["go"] for a in o["allowed"] if a["now"]}, {"Circulate", "Condense", "Warm up"})
        w = o["waiting"]
        self.assertEqual((w["channel"], w["stay"], w["stalled"]), ("DRI-MIX-S", True, False))

    def test_not_recognised(self):
        o = run(snap(codes=(8000, 9200), wait="Waiting for tank pressure > 84000 Pa", monitored="oi.decs.proteox.3CL_PG_01", P={"3CL-PG-01": 40000.0}, **COLLECT))
        self.assertIsNone(o["recognised"])
        self.assertEqual([a["go"] for a in o["allowed"]], ["Idle"])
        self.assertEqual([n["id"] for n in o["nearest"]], ["collectCold"])   # its own procedure first, not "condensing"
        self.assertTrue(all(d["have"] is not d["want"] for n in o["nearest"] for d in n["diff"]))

    def test_missing_reading_is_not_guessed(self):
        s = snap(on=("PTR-01",))
        s["temperatures"]["DRI-MIX-S"]["stale"] = True
        o = run(s)
        self.assertIsNone(o["conditions"]["mcCold"])
        self.assertIsNone(o["recognised"])


class WarmUpTests(unittest.TestCase):
    """Stage codes, conditions and valve positions as recorded on 21 December."""
    def step(self, minor, wait, monitored=None, **k):
        o = run(snap(codes=(8000, minor), wait=wait, monitored=monitored and "oi.decs.proteox." + monitored, **k))
        return o["stepName"], o["waiting"], o

    def test_stages(self):
        n, w, _ = self.step(8000, "Waiting for tank and trap outlet pressures to equalize", P={"3CL-PG-01": 1422.0, "3CL-PG-06": 16320.0})
        self.assertEqual((n, w["value"], w["met"], w["by"]), ("Equalise tank and trap", 14898.0, False, "setpoint"))
        n, w, _ = self.step(8500, "Waiting for turbo(s) < 300 Hz", tp=600.0)
        self.assertEqual((n, w["channel"], w["target"], w["unit"], w["label"], w["by"]), ("Empty the trap, turbo slows down", "TP-01:speed", 300.0, "Hz", "Turbo(s)", "decs"))
        n, w, _ = self.step(9000, "Waiting for still pressure > 1000 Pa", "3CL_PG_02")
        self.assertEqual((n, w["channel"]), ("Start boiling off the mixture", "3CL-PG-02"))
        self.assertEqual(self.step(9000, "Waiting for still pressure < 200 Pa", "3CL_PG_02")[0], "First collection")
        self.assertEqual(self.step(9400, "Waiting for still pressure > 7000 Pa", "3CL_PG_02")[0], "Flush the still with tank gas")
        n, w, _ = self.step(9600, "Waiting for 5 s after flushing")
        self.assertEqual((n, w["value"], w["text"]), ("Close the tank outlet", None, "Waiting for 5 s after flushing"))
        n, w, o = self.step(9200, "Waiting for tank pressure > 84000 Pa", "3CL_PG_01", P={"3CL-PG-01": 42000.0}, **COLLECT)
        self.assertEqual((n, w["label"], w["value"], w["target"], w["pct"]), ("Collect the mixture", "Tank pressure", 42000.0, 84000.0, 0.5))
        self.assertEqual(o["next"]["name"], "Everything off, warm up")
        self.assertEqual(o["todo"]["warmup:6"], [])          # what DECS set is exactly the step
        self.assertIn({"id": "FP-01", "have": "On", "want": "Off"}, o["todo"]["warmup:7"])

    def test_condensing_wording(self):
        o = run(snap(codes=(4000, 4200), wait="Now waiting for MC temperature < 3 K", monitored="oi.decs.temperature_control.DRI_MIX_CL.DRI_MIX_S", T={"DRI-MIX-S": 5.0}))
        self.assertEqual((o["stepName"], o["waiting"]["channel"], o["waiting"]["label"]), ("Wait for the mixing chamber", "DRI-MIX-S", "MC temperature"))

    def test_by_hand_the_tank_setpoint_is_used(self):
        """DECS gave up (IDLE / manual) with the valves still collecting: the panel keeps showing the tank."""
        s = snap(P={"3CL-PG-01": 60000.0}, **COLLECT)
        o = run(s)
        self.assertEqual((o["by"], o["stepName"]), ("devices", "Collect the mixture"))
        self.assertEqual((o["waiting"]["by"], o["waiting"]["target"]), ("setpoint", 84000))
        o = run(s, over={"setpoints": {"tankFull": 59000}})
        self.assertTrue(o["waiting"]["met"])
        self.assertEqual(o["setpoints"]["tankFull"], 59000)

    def series(self, f, minutes, **k):
        logic, o = S.StateLogic(), None
        for i in range(minutes * 2 + 1):
            o = logic.evaluate(DEFN, {}, snap(codes=(8000, 9200), wait="Waiting for tank pressure > 84000 Pa", monitored="oi.decs.proteox.3CL_PG_01",
                                              P={"3CL-PG-01": f(i / 2)}, t=10 ** 9 + i * MIN // 2, **k))
        return o["waiting"]

    def test_rate_and_time_left(self):
        w = self.series(lambda m: 40000 + 260 * m, 15, **COLLECT)
        self.assertAlmostEqual(w["rate"], 260, places=3)
        self.assertAlmostEqual(w["etaMin"], (84000 - 43900) / 260, delta=0.2)
        self.assertFalse(w["stalled"])

    def test_lost_mixture_stalls_below_the_target(self):
        """No rise for 30 min (Stopped: no change for) is a stall; 25 min is not yet."""
        self.assertFalse(self.series(lambda m: 70000 + 20 * (m % 2), 25, **COLLECT)["stalled"])
        w = self.series(lambda m: 70000 + 20 * (m % 2), 35, **COLLECT)
        self.assertTrue(w["stalled"])
        self.assertIsNone(w["etaMin"])
        self.assertLess(w["pct"], 1)

    def test_a_stall_leads_to_finishing_by_hand(self):
        logic, o = S.StateLogic(), None
        for i in range(12 * 2 + 1):
            o = logic.evaluate(DEFN, {"setpoints": {"stallMinutes": 10}}, snap(P={"3CL-PG-01": 70000.0 + 10 * (i % 2)}, t=10 ** 9 + i * MIN // 2, **COLLECT))
        self.assertEqual((o["by"], o["stepName"], o["waiting"]["stalled"]), ("devices", "Collect the mixture", True))
        self.assertEqual((o["next"]["proc"], o["next"]["step"], o["next"]["why"]), ("finishHand", 0, "stalled"))

    def test_within_five_percent_counts_as_reached(self):
        o = run(snap(P={"3CL-PG-01": 80000.0}, **COLLECT))             # 80 kPa of 84 kPa: 4.8 % short
        self.assertEqual((o["waiting"]["met"], o["waiting"]["within"], o["waiting"]["pct"]), (True, True, 1.0))
        o = run(snap(P={"3CL-PG-01": 79000.0}, **COLLECT))
        self.assertFalse(o["waiting"]["met"])
        o = run(snap(P={"3CL-PG-01": 80000.0}, **COLLECT), over={"setpoints": {"doneWithin": 0}})
        self.assertFalse(o["waiting"]["met"])
        o = run(snap(codes=(8000, 9200), wait="Waiting for tank pressure > 84000 Pa", monitored="oi.decs.proteox.3CL_PG_01", P={"3CL-PG-01": 80000.0}, **COLLECT))
        self.assertEqual((o["waiting"]["by"], o["waiting"]["within"], o["waiting"]["target"]), ("decs", True, 84000.0))   # DECS's own target is kept


class ByHandTests(unittest.TestCase):
    """Finishing the collection by hand as done on 22 December 2026 (DECS event log): PTR off, AV-05 and AV-08 closed,
    turbo on for a while, turbo off, AV-01, AV-02, then AV-06, FP-01 and CP-01; heaters left on to warm faster."""

    def test_each_hand_step_is_found_and_timed(self):
        logic, t, open_, on = S.StateLogic(), 10 ** 9, set(COLLECT["open_"]), set(COLLECT["on"])
        heat, T = {"DRI-MIX-H": (40.0, 0.987), "DRI-STL-H": (None, 0.5)}, {"DRI-PT2-S": 35.0, "DRI-MIX-S": 31.0, "SRB-GGS-S": 35.0}
        ev = lambda: logic.evaluate(DEFN, {}, snap(open_=open_, on=on, t=t, T=T, heat=heat))
        self.assertEqual(logic.evaluate(DEFN, {}, snap(open_=open_, on=on, t=t, **{x: COLLECT[x] for x in ("T", "heat")}))["stepName"], "Collect the mixture")
        on.discard("PTR-01")
        o = ev()
        self.assertEqual((o["proc"], o["stepName"], o["waiting"]["met"]), ("finishHand", "Switch the PTR off", True))   # MXC above 5 K: the turbo may start
        open_ -= {"AV-05", "AV-08"}; on.add("TP-01")
        o = ev()
        self.assertEqual((o["stepName"], o["waiting"]["value"], o["waiting"]["target"]), ("Close AV-05 and AV-08, start the turbo", 0.0, 30))
        self.assertEqual(o["interlocks"], [])
        t += 35 * MIN
        self.assertTrue(ev()["waiting"]["met"])
        on.discard("TP-01"); open_.discard("AV-01")
        o = ev()
        self.assertEqual((o["stepName"], o["waiting"]["target"]), ("Stop the turbo, close AV-01", 2))
        t += 3 * MIN
        open_.discard("AV-02")
        self.assertEqual(ev()["stepName"], "Close AV-02")
        t += 12000
        open_.discard("AV-06"); on -= {"FP-01", "CP-01"}
        o = ev()
        self.assertEqual((o["stepName"], o["next"]["name"]), ("Close AV-06, stop FP-01 and CP-01", "Warm up: everything off, warm up"))
        self.assertEqual(o["todo"]["warmup:7"], [{"id": "SRB-GGS-H", "have": "Off", "want": "On"}])
        heat["SRB-GGS-H"] = (0.0, 5.0)
        o = ev()
        self.assertEqual((o["proc"], o["stepName"], o["waiting"]["channel"], o["waiting"]["target"]), ("warmup", "Everything off, warm up", "DRI-PT2-S", 280))
        self.assertEqual(o["todo"]["warmup:7"], [])

    def test_turbo_may_start_by_its_own_gauges_by_hand(self):
        """By hand TP-01 may start once PG-02 (inlet) and PG-03 (outlet, still line) are below 5-7 kPa; DECS waits for the tank."""
        cond = dict(open_=("AV-01", "AV-02", "AV-04", "AV-05"), on=("PTR-01", "FP-01", "CP-01"), T={"DRI-MIX-S": 1.0})
        o = run(snap(P={"3CL-PG-01": 20000.0, "3CL-PG-02": 5000.0, "3CL-PG-03": 6500.0}, **cond))
        w = o["waiting"]
        self.assertEqual((o["by"], o["stepName"], w["label"], w["target"], w["value"], w["met"]),
                         ("devices", "Condense the mixture", "Turbo gauges PG-02 and PG-03", 7000, 6500.0, True))
        w = run(snap(P={"3CL-PG-01": 2000.0, "3CL-PG-02": 5000.0, "3CL-PG-03": 9000.0}, **cond))["waiting"]
        self.assertEqual((w["value"], w["met"]), (9000.0, False))                               # both gauges must be below; the tank does not count
        o = run(snap(codes=(4000, 4300), P={"3CL-PG-01": 6000.0, "3CL-PG-02": 5000.0, "3CL-PG-03": 6500.0}, **cond))
        self.assertEqual((o["waiting"]["label"], o["waiting"]["target"], o["waiting"]["met"]), ("Tank pressure", 3000, False))   # DECS: its own 3 kPa


class InterlockTests(unittest.TestCase):
    def live(self, s, logic=None):
        return [i["id"] for i in run(s, logic)["interlocks"]]

    def test_live_combinations(self):
        self.assertEqual(self.live(snap(**COLLECT)), [])
        self.assertEqual(self.live(snap(open_=("AV-01", "AV-02"), on=("PTR-01", "FP-01", "CP-01"))), ["cpDeadhead"])
        self.assertEqual(self.live(snap(open_=("AV-01", "AV-02", "AV-04"), on=("PTR-01", "TP-01"))), ["tpNoBacking"])
        self.assertEqual(self.live(snap(open_=("AV-01", "AV-04"), on=("PTR-01", "FP-01", "TP-01", "CP-01"))), ["tpNoBacking"])
        hi = run(snap(open_=("AV-01", "AV-02", "AV-04"), on=("PTR-01", "FP-01", "CP-01"), P={"3CL-PG-05": 290000.0}))["interlocks"]
        self.assertEqual([(i["id"], i["kind"]) for i in hi], [("switchTrip", "limit")])
        self.assertIn("300 kPa", hi[0]["text"])
        self.assertEqual(self.live(snap(open_=("AV-01", "AV-02", "AV-04"), on=("PTR-01", "FP-01", "CP-01"), P={"3CL-PG-05": 200000.0})), [])

    def test_av06_closed_just_before_cp01_stops_is_not_flagged(self):
        """Operator: AV-06 is closed first (no back-pressure on the compressor outlet), CP-01 stopped straight after."""
        logic, t = S.StateLogic(), 10 ** 9
        self.assertEqual(self.live(snap(open_=("AV-06",), on=("CP-01",), t=t), logic), [])
        self.assertEqual(self.live(snap(on=("CP-01",), t=t + 5000), logic), [])                     # a moment with all three closed
        self.assertEqual(self.live(snap(on=("CP-01",), t=t + 66000), logic), ["cpDeadhead"])        # left running a minute
        self.assertEqual(self.live(snap(t=t + 70000), logic), [])

    def test_ovc_valve_opened_cold(self):
        logic = S.StateLogic()
        self.assertEqual(self.live(snap(), logic), [])                                          # closed, cold
        self.assertEqual(self.live(snap(open_=("OVC-AV-01",)), logic), ["ovcOpenedCold"])      # opened while cold
        self.assertEqual(self.live(snap(), logic), [])                                          # closed again
        warm = S.StateLogic()
        self.live(snap(T={"DRI-PT2-S": 293.0}), warm)
        self.assertEqual(self.live(snap(open_=("OVC-AV-01",), T={"DRI-PT2-S": 293.0}), warm), [])
        self.assertEqual(self.live(snap(open_=("OVC-AV-01",), T={"DRI-PT2-S": 40.0}), warm), [])   # cooling down with it open is fine

    def test_no_step_breaks_an_interlock(self):
        sp, _ = S.effective(DEFN, {})
        procs = {p["id"]: p for p in DEFN["procedures"]}
        starts = {"finishHand": S.step_states(procs["warmup"])[-2]}                           # from Collect the mixture
        for p in DEFN["procedures"]:
            for st, have in zip(p["steps"], S.step_states(p, starts.get(p["id"]))):
                for il in DEFN["interlocks"]:
                    if "opening" not in il:
                        self.assertFalse(S.violated(il, S.as_snapshot(have), sp), "%s / %s breaks %s" % (p["id"], st["id"], il["id"]))
            opened = [st["id"] for st, a, b in zip(p["steps"][1:], S.step_states(p), S.step_states(p)[1:]) if a.get("OVC-AV-01") != "open" and b.get("OVC-AV-01") == "open"]
            self.assertEqual(opened, [], p["id"])                                                    # only the first cooldown step opens it, from warm


class ProgressTests(unittest.TestCase):
    def test_progress(self):
        self.assertEqual(S.progress(500.0, 0.0, 1000.0, ">"), 0.5)
        self.assertEqual(S.progress(1200.0, 0.0, 1000.0, ">"), 1.0)
        self.assertAlmostEqual(S.progress(30.0, 300.0, 3.0, "<"), 0.5)       # cooling 300 K -> 3 K is shown on a log scale
        self.assertEqual(S.progress(400.0, 300.0, 3.0, "<"), 0.0)
        self.assertIsNone(S.progress(None, 300.0, 3.0, "<"))


class OverrideTests(unittest.TestCase):
    def test_validation(self):
        ok = S.validate_overrides(DEFN, {"setpoints": {"tankFull": 79000, "mcCold": 2, "base": None}, "options": {"trapBypass": True}})
        self.assertEqual(ok, {"setpoints": {"tankFull": 79000}, "options": {"trapBypass": True}})   # defaults are not stored
        for bad in ({"setpoints": {"tankFull": -5}}, {"setpoints": {"tankFull": "84"}}, {"setpoints": {"nope": 1}}, {"setpoints": {"tankFull": True}},
                    {"options": {"trapBypass": 1}}, {"x": 1}):
            with self.assertRaises(ValueError):
                S.validate_overrides(DEFN, bad)

    def test_config_keeps_and_resets(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "gateway.json"
            p.write_text(json.dumps({"system": {"profile": str(ROOT / "config" / "systems" / "proteox.json")}, "states": {"setpoints": {"tankFull": 80000, "gone": 1}}}))
            c = Config(p)
            self.assertEqual(c.section("states")["setpoints"], {"tankFull": 80000})   # an unknown old setpoint does not stop the gateway
            c.update({"states": {"setpoints": {"mcCold": 1.5}}})
            self.assertEqual(Config(p).section("states")["setpoints"], {"tankFull": 80000, "mcCold": 1.5})
            c.update({"states": {"setpoints": {"tankFull": None}}})
            self.assertEqual(Config(p).section("states")["setpoints"], {"mcCold": 1.5})


if __name__ == "__main__":
    unittest.main()
