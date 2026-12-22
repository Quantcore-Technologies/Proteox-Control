import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen, build_opener, ProxyHandler

from fridge_gateway import decs_records as R
from fridge_gateway import mapping
from fridge_gateway import auth
from fridge_gateway.api import serve
from fridge_gateway.config import Config
from fridge_gateway.decs_direct import ALLOWED, assert_readable, read_credentials
from fridge_gateway.gateway import Gateway
from fridge_gateway.http_client import GetClient, UpstreamError, check_url
from fridge_gateway.sources import parse_pi_reading

FIX = Path(__file__).parent / "fixtures"
LATEST = json.loads((FIX / "latest.json").read_text())
STATUS = json.loads((FIX / "decs-status.json").read_text())
RELAY = json.loads((FIX / "relay.json").read_text())


class FakeClient:
    """Stands in for GetClient. Records every URL; fails selected hosts."""

    def __init__(self):
        self.calls = []
        self.down = set()

    def get_json(self, url, params=None, timeout=8.0, max_bytes=0):
        self.calls.append(url)
        for d in self.down:
            if d in url:
                raise UpstreamError("unreachable: test")
        if url.endswith("/api/latest"):
            return LATEST, 3.0
        if url.endswith("/api/decs-status"):
            return STATUS, 4.0
        if url.endswith("/healthz"):
            return {"ok": True}, 1.0
        if "chilled-water" in url:
            return RELAY, 2.0
        if url.endswith("/api/decs-steps"):
            return {"changes": [{"t": 1, "device": "AV-03", "action": "Opened", "secret": "x"}]}, 1.0
        if url.endswith("/api/v1/data"):
            return {"data": [{"timestamp_ms": 1000, "value": 0.025, "valid": True}], "next_cursor": None}, 1.0
        raise UpstreamError("unreachable: unknown")


def make_gateway(tmp, client=None, **overrides):
    # Tests never open a real DECS session: direct reads are "off" unless a test mocks them.
    cfg = {"logging": {"database": str(Path(tmp) / "t.sqlite3")}, "water": {"order": ["relay", "dashboard"]},
           "decsDirect": {"mode": "off"}, "server": {"usersFile": "users.json"}}
    for k, v in overrides.items():
        cfg.setdefault(k, {}).update(v)
    path = Path(tmp) / "gateway.json"
    path.write_text(json.dumps(cfg))
    return Gateway(Config(path), client=client or FakeClient())


class RecordTests(unittest.TestCase):
    def test_source_timestamp(self):
        self.assertEqual(R.source_ms([0, 0, 1797778051, 991892992, 57.27, True]), 1797778051991)
        self.assertIsNone(R.source_ms([0, 0, 0, 0, 1.0, True]))

    def test_invalid_measurement_has_no_value(self):
        m = R.measurement([0, 0, 1797778051, 0, 0.0, False], "temperature")
        self.assertIsNone(m["value"])
        self.assertFalse(m["valid"])
        self.assertIsNone(R.measurement([10, 0, 1, 0, 5.0, True], "temperature"))

    def test_states(self):
        self.assertEqual(R.device_state([1000, 0, 1, 0, 1, True, 1], "valve")["actual"], "Open")
        self.assertEqual(R.device_state([1030, 0, 1, 0, 0, True, 0], "pump")["actual"], "Off")
        self.assertEqual(R.device_state([1030, 0, 1, 0, 1, False, 1], "pump")["actual"], "Unavailable")
        self.assertEqual(R.fridge_state([5000, 0, 1, 0, 5000, 5500, 0])["minor"], "Bypass On")
        self.assertEqual(R.ui_state(2000, 1230), "GGHS_ON")
        self.assertEqual(R.ui_state(8000, 9990), "WARMING")

    def test_snapshot_from_live_fixtures(self):
        snap = R.build_snapshot(STATUS["records"], LATEST["readings"], now=LATEST["generatedAt"])
        self.assertEqual(snap["fridge"]["major"], "IDLE")
        self.assertAlmostEqual(snap["temperatures"]["DRI-MIX-S"]["value"], 0.0249208)
        self.assertEqual(snap["temperatures"]["DRI-MIX-S"]["via"], "visa")
        self.assertEqual(snap["pressures"]["3SP-PG-01"]["value"], 1550)   # only in DECS records
        self.assertEqual(snap["pressures"]["3SP-PG-01"]["via"], "decs")
        self.assertEqual(snap["valves"]["AV-06"]["actual"], "Closed")
        self.assertEqual(snap["valves"]["AV-07"]["actual"], "Open")
        self.assertEqual(snap["pumps"]["CP-01"]["actual"], "Off")
        self.assertEqual(snap["pumps"]["CP-01"]["serviceHours"], -3001)
        self.assertEqual(snap["heaters"]["SRB-GGS-H"]["enabled"], False)
        self.assertEqual(snap["cooler"]["state"], "running")
        self.assertEqual(snap["water"]["value"], 10.75)
        self.assertEqual(set(snap["temperatures"]), {t[0] for t in mapping.TEMPERATURES})
        rows = R.numeric_rows(snap)
        self.assertIn("DRI-MIX-S", [r[0] for r in rows])

    def test_snapshot_without_latest_uses_decs(self):
        snap = R.build_snapshot(STATUS["records"], None, now=STATUS["generatedAt"])
        self.assertAlmostEqual(snap["temperatures"]["DRI-MIX-S"]["value"], 0.024917)
        self.assertEqual(snap["temperatures"]["DRI-MIX-S"]["via"], "decs")

    def test_own_decs_reading_wins_conflicts(self):
        uri = mapping.CHANNELS["DRI-MIX-S"]["decsUri"] if "decsUri" in mapping.CHANNELS["DRI-MIX-S"] else \
            next(u for t in mapping.TEMPERATURES if t[0] == "DRI-MIX-S" for u in t if isinstance(u, str) and u.startswith("oi.decs"))
        t = LATEST["generatedAt"]
        recs = dict(STATUS["records"])
        recs[uri] = dict(recs[uri], receivedAt=t, via="decs-direct")       # own session, fresh
        snap = R.build_snapshot(recs, LATEST["readings"], now=t)
        self.assertEqual(snap["temperatures"]["DRI-MIX-S"]["via"], "decs-direct")
        self.assertAlmostEqual(snap["temperatures"]["DRI-MIX-S"]["value"], 0.024917)
        recs[uri] = dict(recs[uri], receivedAt=t - 120000)                   # stale own read: dashboard VISA again
        self.assertEqual(R.build_snapshot(recs, LATEST["readings"], now=t)["temperatures"]["DRI-MIX-S"]["via"], "visa")


class SafetyTests(unittest.TestCase):
    def test_direct_allowlist_has_no_setters(self):
        for uri in ALLOWED:
            self.assertEqual(assert_readable(uri), uri)
            self.assertNotIn("set_", uri)
        for bad in ("oi.decs.temperature_control.DRI_MIX_CL.set_setpoint",
                    "oi.decs.proteox.3CL_GHS.3CL_AV_01.set_state", "oi.decs.proteox.eventlog",
                    "oi.decs.proteox.claim_control", "oi.decs.anything"):
            with self.assertRaises(PermissionError):
                assert_readable(bad)

    def test_direct_allowlist_covers_existing_bridge_topics(self):
        topics = ["oi.decs.proteox.3CL_GHS.3CL_AV_01.state", "oi.decs.proteox.state",
                  "oi.decs.temperature_control.DRI_MIX_CL.DRI_MIX_H.power", "oi.decs.proteox.3SP_PG_01.pressure"]
        for t in topics:
            self.assertIn(t, ALLOWED)

    def test_credentials_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.env"
            p.write_text('WAMP_USER=u\nWAMP_USER_SECRET="s"\n')
            self.assertEqual(read_credentials(p), ("u", "s"))

    def test_url_checks(self):
        for bad in ("ftp://x", "http://user:pw@host", "file:///c:/x", "host:80"):
            with self.assertRaises(ValueError):
                check_url(bad)

    def test_client_only_sends_get(self):
        seen = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(self.command)
                body = b'{"ok": 1}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                seen.append("POST")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            data, _ = GetClient().get_json("http://127.0.0.1:%d/x" % srv.server_port, params={"a": 1})
            self.assertEqual(data, {"ok": 1})
            self.assertEqual(seen, ["GET"])
            self.assertFalse([m for m in dir(GetClient) if m.lower().startswith(("post", "put", "delete", "patch"))])
        finally:
            srv.shutdown()

    def test_pi_payloads(self):
        self.assertEqual(parse_pi_reading([{"temperature_c": 9.0, "timestamp": "t1"},
                                           {"temperature_c": 10.0, "timestamp": "t2"}]), (10.0, "t2"))
        self.assertEqual(parse_pi_reading({"temperature": 11.5, "timestamp": "t"}), (11.5, "t"))
        with self.assertRaises(UpstreamError):
            parse_pi_reading({"status": "ok"})


class LiveShapeTests(unittest.TestCase):
    def test_pi_temperature_line(self):
        # GET http://10.22.197.212/api/temperature returns one record like a line of temp.md
        line = '{"temperature_c":10.0,"timestamp":"2026-12-20T14:04:46.550333"}'
        self.assertEqual(parse_pi_reading(json.loads(line)), (10.0, "2026-12-20T14:04:46.550333"))

    def test_control_mode(self):
        recs = dict(STATUS["records"])
        snap = R.build_snapshot(recs, None, now=STATUS["generatedAt"])
        self.assertEqual((snap["control"]["mode"], snap["control"]["inferred"]), ("Remote", True))
        recs[mapping.SESSION_URIS["control_mode"]] = {"record": [1], "receivedAt": STATUS["generatedAt"]}
        recs[mapping.SESSION_URIS["controller"]] = {"record": [1, "Admin_Controller"], "receivedAt": STATUS["generatedAt"]}
        c = R.build_snapshot(recs, None, now=STATUS["generatedAt"])["control"]
        self.assertEqual((c["mode"], c["inferred"], c["controller"], c["controlled"]),
                         ("Remote", False, "Admin_Controller", True))
        recs[mapping.SESSION_URIS["control_mode"]] = {"record": [0], "receivedAt": STATUS["generatedAt"]}
        self.assertEqual(R.build_snapshot(recs, None)["control"]["mode"], "Local")


class PtrCompressorTests(unittest.TestCase):
    def test_shi_f100_records(self):
        # Live getter replies from 2026-12-20 (DECS reports K; snapshot shows degC).
        base, t = mapping.PTR_BASE, LATEST["generatedAt"]
        recs = dict(STATUS["records"])
        for suffix, rec in ((".inlet_water.temperature", [0, 0, 1797781784, 155354880, 284.15, True]),
                            (".outlet_water.temperature", [0, 0, 1797781784, 162507776, 304.15, True]),
                            (".helium.temperature", [0, 0, 1797781784, 176643840, 328.15, True]),
                            (".cooler_helium.temperature", [0, 0, 1797781784, 183545344, 287.15, True]),
                            (".high_side.pressure", [10, 0, 1797781784, 199787776, 2190000.0, True])):
            recs[base + suffix] = {"record": rec, "receivedAt": t}
        recs[base + ".oil.temperature"] = {"record": None, "error": "wamp.error.invalid_uri", "receivedAt": t}
        snap = R.build_snapshot(recs, LATEST["readings"], now=t)
        pc = snap["ptrCompressor"]
        self.assertEqual(pc["model"], "SHI F-100")
        self.assertAlmostEqual(pc["channels"]["PTR-01:water-in"]["value"], 11.0)
        self.assertAlmostEqual(pc["channels"]["PTR-01:helium"]["value"], 55.0)
        self.assertEqual(pc["waterDeltaK"], 20.0)
        self.assertNotIn("PTR-01:oil", pc["channels"])          # not provided by this compressor
        from fridge_gateway import limits as LIM
        LIM.annotate(snap, copy_defaults())
        self.assertEqual(pc["channels"]["PTR-01:water-in"]["status"], "ok")
        self.assertIn("PTR-01:water-in", [r[0] for r in R.numeric_rows(snap)])
        for uri in (base + ".inlet_water.temperature", base + ".cooler_helium.temperature"):
            self.assertEqual(assert_readable(uri), uri)


class CatalogTests(unittest.TestCase):
    def test_catalog_is_getters_only(self):
        from fridge_gateway import catalog as CAT
        self.assertGreater(len(CAT.CATALOG), 200)
        for uri, e in CAT.CATALOG.items():
            self.assertTrue(set(e["types"]) & {"E", "H"}, uri)
            self.assertNotIn("set_", uri)
            assert_readable(uri) if not any(w in uri for w in ("start", "stop", "reset", "claim")) else None
        with self.assertRaises(PermissionError):
            assert_readable("oi.decs.proteox.3CL_GHS.3CL_AV_01.set_state")

    def test_views_validation_and_extra_snapshot(self):
        from fridge_gateway import catalog as CAT
        v = CAT.validate_views({"extra": [{"uri": mapping.PTR_BASE + ".low_side.pressure", "label": "PTR low",
                                           "panel": "cooler", "pin3d": "cmp"}]})
        self.assertEqual(v["extra"][0]["panel"], "cooler")
        for bad in ({"extra": [{"uri": "oi.decs.nope"}]}, {"extra": [{"uri": mapping.PTR_BASE + ".low_side.pressure", "panel": "x"}]},
                    {"extra": [{"uri": mapping.PTR_BASE + ".low_side.pressure", "pin3d": "moon"}]}):
            with self.assertRaises(ValueError):
                CAT.validate_views(bad)
        recs = {mapping.PTR_BASE + ".low_side.pressure": {"record": [10, 0, 1797781784, 0, 470000.0, True], "receivedAt": 1},
                mapping.THERMAL + "DRI_MIX_CL.setpoint": {"record": [1050, 0, 1797778051, 0, 0, 0, 0], "receivedAt": 1}}
        out = CAT.extra_snapshot(recs, CAT.validate_views({"extra": v["extra"] + CAT.DEFAULT_VIEWS["extra"][:1]}), 2, 30000)
        self.assertEqual((out[0]["display"], out[0]["available"]), ("470.00 kPa", True))
        self.assertEqual(out[1]["display"], "off")                     # MXC loop setpoint 0 = off
        with tempfile.TemporaryDirectory() as tmp:
            c = Config(Path(tmp) / "g.json")
            self.assertEqual(len(c.section("views")["extra"]), 4)         # defaults
            c.update({"views": v})
            self.assertEqual(c.section("views")["extra"][0]["label"], "PTR low")


class LimitTests(unittest.TestCase):
    def test_live_fixture_statuses(self):
        from fridge_gateway import limits as LIM
        snap = R.build_snapshot(STATUS["records"], LATEST["readings"], now=LATEST["generatedAt"])
        LIM.annotate(snap, copy_defaults())
        self.assertEqual(snap["limits"]["profile"], "cold")            # MC 24.9 mK
        self.assertEqual(snap["temperatures"]["DRI-MIX-S"]["status"], "ok")
        self.assertEqual(snap["pressures"]["3CL-PG-04"]["status"], "ok")  # 49 kPa < 70 kPa bypass
        self.assertEqual(snap["pumps"]["CP-01"]["serviceStatus"], "alarm")  # -3001 h overdue
        self.assertEqual(snap["switches"]["PS-02"]["pressure"], "Normal")

    def test_classify_bands(self):
        from fridge_gateway import limits as LIM
        e = LIM.DEFAULT_LIMITS["3CL-PG-01"]
        self.assertEqual(LIM.classify(1000, e, "cold"), "ok")
        self.assertEqual(LIM.classify(5000, e, "cold"), "warn")
        self.assertEqual(LIM.classify(86000, e, "cold"), "alarm")      # > 85 kPa max working pressure
        self.assertEqual(LIM.classify(80000, e, "warm"), "ok")
        self.assertEqual(LIM.classify(60, LIM.DEFAULT_LIMITS["DRI-MIX-S"], "cold"), "range")  # > 45 K sensor range

    def test_better_direction_and_grade(self):
        from fridge_gateway import limits as LIM
        pt2 = LIM.DEFAULT_LIMITS["DRI-PT2-S"]                         # optimal 2.5-4.5 K, alarm < 6 K, lower is better
        self.assertEqual(pt2["better"], "low")
        self.assertEqual(LIM.classify(2.0, pt2, "cold"), "ok")          # below the band is fine when lower is better
        self.assertLess(LIM.grade(2.6, pt2, "cold"), LIM.grade(4.4, pt2, "cold"))   # greener when colder
        self.assertLessEqual(LIM.grade(4.4, pt2, "cold"), LIM.OK_SPAN)
        self.assertGreater(LIM.grade(5.5, pt2, "cold"), LIM.OK_SPAN)
        ovc = LIM.DEFAULT_LIMITS["OVC-PG-01"]
        self.assertEqual(ovc["fill"]["mode"], "vacuum-log")
        self.assertEqual(LIM.classify(0.04, ovc, "cold"), "ok")
        stl = LIM.DEFAULT_LIMITS["DRI-STL-S"]                           # still: stay inside the band
        self.assertEqual(stl["better"], "band")
        self.assertEqual(LIM.grade(0.9, stl, "cold"), 0.0)
        svc = LIM.DEFAULT_LIMITS["CP-01:service"]                       # hours to service: higher is better
        self.assertEqual(LIM.classify(9000, svc, "cold"), "ok")
        self.assertGreater(LIM.grade(100, svc, "cold"), LIM.OK_SPAN)
        self.assertEqual(LIM.validate_settings({"overrides": {"3SP-PG-01": {"better": "low"}}})["overrides"]["3SP-PG-01"]["better"], "low")
        with self.assertRaises(ValueError):
            LIM.validate_settings({"overrides": {"3SP-PG-01": {"better": "up"}}})

    def test_views_hidden_partial_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Config(Path(tmp) / "g.json")
            n = len(c.section("views")["extra"])
            c.update({"views": {"hidden": ["DRI-STL-S", "3SP-PG-01"]}})
            self.assertEqual(c.section("views")["hidden"], ["3SP-PG-01", "DRI-STL-S"])
            self.assertEqual(len(c.section("views")["extra"]), n)          # extras kept
            with self.assertRaises(ValueError):
                c.update({"views": {"hidden": ["NOT-A-CHANNEL"]}})

    def test_limits_settings_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Config(Path(tmp) / "g.json")
            c.update({"limits": {"colors": {"ok": "#00ff00"}, "profile": "cold",
                                 "overrides": {"DRI-MIX-S": {"profiles": {"cold": {"optimal": [None, 0.015]}}}}}})
            lim = c.section("limits")
            self.assertEqual((lim["colors"]["ok"], lim["colors"]["alarm"], lim["profile"]), ("#00FF00", "#E51400", "cold"))
            from fridge_gateway import limits as LIM
            self.assertEqual(LIM.effective(lim)["DRI-MIX-S"]["profiles"]["cold"]["optimal"], [None, 0.015])
            c.update({"limits": {"overrides": {"DRI-MIX-S": None}}})   # reset to manual default
            self.assertEqual(c.section("limits")["overrides"], {})
            for bad in ({"limits": {"colors": {"ok": "red"}}}, {"limits": {"profile": "hot"}},
                        {"limits": {"overrides": {"NOPE": {}}}},
                        {"limits": {"overrides": {"DRI-MIX-S": {"profiles": {"cold": {"optimal": [2, 1]}}}}}}):
                with self.assertRaises(ValueError):
                    c.update(bad)


def copy_defaults():
    from fridge_gateway import limits as LIM
    import copy
    return copy.deepcopy(LIM.DEFAULT_SETTINGS)


class ConfigTests(unittest.TestCase):
    def test_host_port_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Config(Path(tmp) / "g.json")
            c.update({"fridge": {"dashboardUrl": {"host": "10.1.2.3", "port": 9000}},
                      "decsDirect": {"routerUrl": {"port": 8081}, "realm": "ucss2"}})
            self.assertEqual(c.section("fridge")["dashboardUrl"], "http://10.1.2.3:9000")
            self.assertEqual(c.section("decsDirect")["routerUrl"], "ws://192.168.1.254:8081/ws")
            for bad in ({"fridge": {"dashboardUrl": {"host": "bad host!"}}},
                        {"fridge": {"dashboardUrl": {"port": 70000}}},
                        {"decsDirect": {"realm": "a b"}}, {"decsDirect": {"mode": "control"}}):
                with self.assertRaises(ValueError):
                    c.update(bad)

    def test_update_whitelist(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "g.json"
            c = Config(path)
            self.assertEqual(c.section("logging")["intervalSeconds"], 60)
            c.update({"logging": {"intervalSeconds": 300}, "water": {"piUrl": "http://10.0.0.5:5000/"}})
            self.assertEqual(json.loads(path.read_text())["logging"]["intervalSeconds"], 300)
            self.assertEqual(c.section("water")["piUrl"], "http://10.0.0.5:5000")
            for bad in ({"logging": {"intervalSeconds": 7}}, {"decsDirect": {"credentialsFile": "x"}},
                        {"fridge": {"dashboardUrl": "javascript:alert(1)"}}, {"server": {"port": 1}}):
                with self.assertRaises(ValueError):
                    c.update(bad)


class GatewayTests(unittest.TestCase):
    def test_refresh_logs_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = make_gateway(tmp)
            snap = g.refresh()
            self.assertEqual(snap["source"]["fridge"], "proteox-dashboard")
            self.assertEqual(snap["source"]["water"], "relay")
            self.assertGreater(g.store.stats()["readings"], 20)
            self.assertFalse(any(u.endswith(("/set", "/control")) for u in g.client.calls))
            g.stop()

    def test_failover_scope_supplement_then_full(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            g = make_gateway(tmp, client, decsDirect={"mode": "failover", "preferOwn": False})
            with mock.patch.object(g.direct, "start"), mock.patch.object(g.direct, "running", return_value=False):
                g.refresh()   # dashboard up: only what it lacks (compressor, UPS, session, extras)
                self.assertEqual(g.direct.cfg["scope"], "supplement")
                self.assertIn(mapping.PTR_BASE + ".inlet_water.temperature", g.direct.cfg["supplementUris"])
                self.assertNotIn(mapping.THERMAL + "DRI_MIX_CL.DRI_MIX_S.temperature", g.direct.cfg["supplementUris"])
                client.down.add(":8088")
                for _ in range(3):
                    snap = g.refresh()
                self.assertEqual(g.direct.cfg["scope"], "full")   # dashboard down: everything
                self.assertEqual(snap["source"]["fridge"], "none")
            g.config.update({"decsDirect": {"preferOwn": True}})
            client.down.discard(":8088")
            with mock.patch.object(g.direct, "start"), mock.patch.object(g.direct, "running", return_value=False):
                g.refresh()   # own values preferred: read every channel even with the dashboard up
                self.assertEqual(g.direct.cfg["scope"], "full")
            g.stop()

    def test_endpoint_override_renames_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            g = make_gateway(tmp, client)
            wrong = mapping.THERMAL + "DRI_MIX_CL.DRI_MIX_S.temperatur"   # a mistyped name
            g.config.update({"endpoints": {"DRI-MIX-S": {"uri": wrong, "visa": "get_MC_T_typo"}}})
            g.apply_config()
            snap = g.refresh()
            self.assertIsNone(snap["temperatures"]["DRI-MIX-S"]["value"])
            row = next(r for r in g.endpoint_table() if r["id"] == "DRI-MIX-S")
            self.assertEqual((row["uri"], row["ok"], row["edited"]), (wrong, False, True))
            self.assertEqual(assert_readable(wrong), wrong)               # corrected names stay readable
            g.config.update({"endpoints": {"DRI-MIX-S": None}})        # restore default
            g.apply_config()
            self.assertAlmostEqual(g.refresh()["temperatures"]["DRI-MIX-S"]["value"], 0.0249208)
            with self.assertRaises(ValueError):
                g.config.update({"endpoints": {"AV-01": {"uri": "oi.decs.proteox.3CL_GHS.3CL_AV_01.set_state"}}})
            g.stop()
            mapping.apply_endpoints()

    def test_primary_mode_reads_decs_without_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            g = make_gateway(tmp, client, decsDirect={"mode": "primary"})
            g.direct.cycles = 1
            g.direct.health.state = "up"
            with mock.patch.object(g.direct, "start"), mock.patch.object(g.direct, "running", return_value=True), \
                    mock.patch.object(g.direct, "snapshot", return_value=STATUS["records"]):
                snap = g.refresh()
                self.assertEqual(snap["source"]["fridge"], "decs-direct")
                self.assertFalse([u for u in client.calls if ":8088" in u])
                g.direct.health.state = "down"   # direct lost -> dashboard fallback
                snap = g.refresh()
                self.assertEqual(snap["source"]["fridge"], "proteox-dashboard")
            g.stop()

    def test_mode_off_never_starts_direct(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient()
            client.down.add(":8088")
            g = make_gateway(tmp, client, decsDirect={"mode": "off"})
            with mock.patch.object(g.direct, "start") as start:
                for _ in range(5):
                    g.refresh()
                start.assert_not_called()
            g.stop()


class DirectReconnectTests(unittest.TestCase):
    def test_lost_connection_ends_the_session(self):
        import asyncio
        from fridge_gateway.decs_direct import DecsDirect
        from fridge_gateway.health import HealthBoard

        class TransportLost(Exception):
            pass

        class Dead:
            calls = 0

            async def read(self, uri, timeout):
                Dead.calls += 1
                raise TransportLost()
        d = DecsDirect({"routerUrl": "ws://x/ws", "pollSeconds": 2, "scope": "full"}, HealthBoard(3))
        asyncio.run(asyncio.wait_for(d._poll(Dead()), 5))      # returns instead of failing forever
        self.assertEqual((d.state, Dead.calls), ("reconnecting", 1))


class ReadBackTests(unittest.TestCase):
    def test_newer_read_back_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = make_gateway(tmp)
            uri = "oi.decs.proteox.3CL_GHS.3CL_AV_03.state"
            now = R.now_ms()
            g.fresh_record(uri, {"record": [1000, 0, 200, 0, 1, True, 1], "receivedAt": now, "via": "control"})
            self.assertTrue(g._wake.is_set())
            recs = {uri: {"record": [1000, 0, 100, 0, 0, True, 0], "receivedAt": now}}
            g._overlay_fresh(recs, now)
            self.assertEqual(recs[uri]["record"][4], 1)            # read-back is newer
            recs = {uri: {"record": [1000, 0, 300, 0, 0, True, 0], "receivedAt": now}}
            g._overlay_fresh(recs, now)
            self.assertEqual(recs[uri]["record"][4], 0)            # a newer poll wins
            g._overlay_fresh({}, now + 61000)
            self.assertEqual(g._fresh, {})                         # dropped after a minute
            g.stop()


class TurboTests(unittest.TestCase):
    """Records as read from this system on 2026-12-21."""
    B = "oi.decs.proteox.3CL_TP."

    def snap(self, records, now=1797880997000):
        recs = {self.B + k: {"record": v, "receivedAt": now, "via": "decs-direct"} for k, v in records.items()}
        return R.build_snapshot(recs, None, None, now=now)

    def test_speed_bearing_power(self):
        s = self.snap({"speed": [1010, 0, 1797880996, 698566912, 819.0, True, 820.0],
                       "3CL_TP_01.bearing.temperature": [0, 0, 1797880996, 718791168, 287.15],
                       "3CL_TP_01.motor.power": [70, 0, 1797880996, 757324288, 31.0]})
        tp = s["pumps"]["TP-01"]
        self.assertEqual((tp["speed"]["value"], tp["speed"]["unit"], tp["speed"]["full"]), (819.0, "Hz", 820))
        self.assertEqual((tp["bearing"]["value"], tp["bearing"]["unit"]), (14.0, "degC"))
        self.assertEqual(tp["power"]["value"], 31.0)
        rows = {r[0]: r[1] for r in R.numeric_rows(s)}
        self.assertEqual((rows["TP-01:speed"], rows["TP-01:bearing"]), (819.0, 14.0))
        self.assertIn("TP-01:speed", mapping.CHANNELS)

    def test_missing_or_invalid(self):
        self.assertNotIn("speed", self.snap({})["pumps"]["TP-01"])
        self.assertIsNone(self.snap({"speed": [1010, 0, 1797880996, 0, 5.0, False, 0.0]})["pumps"]["TP-01"]["speed"]["value"])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.g = make_gateway(self.tmp.name)
        self.g.refresh()
        self.srv = serve(self.g, "127.0.0.1", 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_port
        self.opener = build_opener(ProxyHandler({}))

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.g.stop()
        self.tmp.cleanup()

    def req(self, path, method="GET", body=None, headers=None):
        r = Request(self.base + path, method=method, data=body, headers=headers or {})
        try:
            with self.opener.open(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_reads(self):
        status, live = self.req("/api/live")
        self.assertEqual(status, 200)
        self.assertEqual(live["valves"]["AV-01"]["actual"], "Open")
        self.assertEqual(self.req("/api/channels")[0], 200)
        self.assertEqual(self.req("/api/health")[0], 200)
        status, hist = self.req("/api/history?channel=DRI-MIX-S&range=1h")
        self.assertEqual((status, hist["source"]), (200, "history-api"))
        status, hist = self.req("/api/history?channel=3SP-PG-01&range=1h")
        self.assertEqual((status, hist["source"]), (200, "local"))
        self.assertEqual(self.req("/api/history?channel=nope&range=1h")[0], 400)
        status, ev = self.req("/api/events?limit=5")
        self.assertEqual(status, 200)
        self.assertNotIn("secret", ev["changes"][0])

    def login(self, user="lab", password="correct horse"):
        return self.req("/api/login", "POST", json.dumps({"user": user, "password": password}).encode())

    def users_file(self):
        return self.g.config.resolve(self.g.config.section("server")["usersFile"])

    def bearer(self):
        auth.set_user(self.users_file(), "lab", "correct horse")
        status, out = self.login()
        self.assertEqual((status, out["user"]), (200, "lab"))
        return {"Authorization": "Bearer " + out["token"]}

    def test_many_browsers_at_once(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.req("/api/live")[0])) for _ in range(80)]
        [t.start() for t in ts]
        [t.join(20) for t in ts]
        self.assertEqual(out, [200] * 80)

    def test_writes_locked(self):
        body = json.dumps({"logging": {"intervalSeconds": 300}}).encode()
        self.assertEqual(self.req("/api/config", "POST", body, {"Content-Type": "application/json"})[0], 401)
        self.assertEqual(self.login()[0], 403)   # no login set on this gateway
        self.assertEqual(self.req("/api/live", "POST", body)[0], 405)
        self.assertEqual(self.req("/api/config", "PUT", body)[0], 405)
        self.assertEqual(self.req("/api/config", "DELETE")[0], 405)

    def test_control_api_off_by_default(self):
        body = json.dumps({"device": "AV-02", "action": "open"}).encode()
        self.assertEqual(self.req("/api/control/command", "POST", body)[0], 401)
        hdr = self.bearer()
        with mock.patch("fridge_gateway.control.WampLink") as link:   # must never be built while control is off
            status, out = self.req("/api/control/claim", "POST", b"{}", hdr)
            self.assertEqual(status, 403)
            self.assertFalse(out["control"]["enabled"])
            self.assertEqual(self.req("/api/control/command", "POST", body, hdr)[0], 403)
            link.assert_not_called()
        status, out = self.req("/api/control")
        self.assertEqual(status, 200)
        self.assertEqual(out["control"]["locked"], ["AV-07", "OVC-AV-01"])
        self.assertEqual([(r["device"], r["ok"]) for r in out["log"]][:1], [("AV-02", False)])
        self.assertTrue(self.req("/api")[1]["readOnly"])
        live = self.req("/api/live")[1]
        self.assertFalse(live["operate"]["claimed"])
        self.assertTrue(live["readOnly"])
        self.assertIn("mode", live["control"])            # DECS's own session info is untouched

    def test_settings_with_login(self):
        body = json.dumps({"logging": {"intervalSeconds": 300}}).encode()
        hdr = self.bearer()
        self.assertEqual(self.req("/api/config", "POST", body, {"Authorization": "Bearer wrong"})[0], 401)
        self.assertEqual(self.req("/api/config")[1]["editable"], False)
        self.assertEqual(self.req("/api/config", headers=hdr)[1]["editable"], True)
        self.assertEqual(self.req("/api/session", headers=hdr)[1], {"user": "lab", "loginConfigured": True})
        status, out = self.req("/api/config", "POST", body, hdr)
        self.assertEqual(status, 200)
        self.assertEqual(out["applied"], {"logging.intervalSeconds": 300})
        self.assertEqual(out["endpoints"][0]["port"], 8088)
        self.assertEqual(self.req("/api/logout", "POST", b"", hdr)[0], 200)
        self.assertEqual(self.req("/api/config", "POST", body, hdr)[0], 401)

    def test_login_limits_and_storage(self):
        auth.set_user(self.users_file(), "lab", "correct horse")
        self.assertNotIn("correct horse", Path(self.users_file()).read_text())
        self.assertEqual(self.login(user="nobody")[0], 401)
        for _ in range(4):
            self.assertEqual(self.login(password="wrong password")[0], 401)
        self.assertEqual(self.login()[0], 429)   # the right password is refused too while locked
        self.assertEqual(self.req("/api/login", "POST", b"[1]")[0], 400)
        for user, pw in (("", "long enough"), ("a b", "long enough"), ("lab", "short")):
            with self.assertRaises(ValueError):
                auth.set_user(self.users_file(), user, pw)

    def test_session_expiry(self):
        now = [0.0]
        a = auth.Auth(self.users_file(), clock=lambda: now[0])
        auth.set_user(self.users_file(), "lab", "correct horse")
        hdr = "Bearer " + a.login("lab", "correct horse", "x")[0]
        now[0] = auth.IDLE_S - 1
        self.assertEqual(a.user(hdr), "lab")
        now[0] += auth.IDLE_S + 1
        self.assertIsNone(a.user(hdr))
        for _ in range(auth.MAX_FAILS):
            with self.assertRaises(auth.LoginError):
                a.login("lab", "nope nope", "y")
        a.login("lab", "correct horse", "z")     # another address is not locked out
        now[0] += auth.FAIL_WINDOW_S + 1
        a.login("lab", "correct horse", "y")     # and the lock ends

    def test_check_endpoint(self):
        body = json.dumps({"target": "dashboard", "host": "130.209.177.88", "port": 8088}).encode()
        self.assertEqual(self.req("/api/config/check", "POST", body)[0], 401)   # locked without a login
        hdr = self.bearer()
        status, out = self.req("/api/config/check", "POST", body, hdr)
        self.assertEqual((status, out["ok"], out["url"]), (200, True, "http://130.209.177.88:8088"))
        status, out = self.req("/api/config/check", "POST", json.dumps({"target": "waterRelay"}).encode(), hdr)
        self.assertTrue(out["ok"])
        self.assertEqual(self.req("/api/config/check", "POST", json.dumps({"target": "x"}).encode(), hdr)[0], 400)
        status, cfg = self.req("/api/config")
        self.assertEqual([e["id"] for e in cfg["endpoints"]],
                         ["dashboard", "historyApi", "decsRouter", "waterPi", "waterRelay"])


if __name__ == "__main__":
    unittest.main()
