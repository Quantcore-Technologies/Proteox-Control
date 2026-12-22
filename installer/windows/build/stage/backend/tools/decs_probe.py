"""Bounded live test of the read-only DECS session.

Runs the gateway's DecsDirect service thread for a few poll cycles, then stops it. Before,
during and after, it reads the existing dashboard's bridge health (GET 8088 /api/decs-status)
to show the existing observer kept recording. Prints decoded values next to the dashboard's.

    python tools/decs_probe.py --config config/gateway.json --cycles 2
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fridge_gateway import decs_records as R  # noqa: E402
from fridge_gateway import mapping  # noqa: E402
from fridge_gateway.config import Config  # noqa: E402
from fridge_gateway.decs_direct import DecsDirect  # noqa: E402
from fridge_gateway.health import HealthBoard  # noqa: E402
from fridge_gateway.http_client import GetClient, UpstreamError  # noqa: E402


def bridge_health(client, base):
    try:
        doc, _ = client.get_json(base + "/api/decs-status", timeout=6)
        rec = doc.get("recording") or {}
        return {"state": rec.get("state"), "publications": rec.get("publications"),
                "lastPublicationAgeS": round((R.now_ms() - (rec.get("lastPublicationAt") or 0)) / 1000, 1),
                "subscriptions": rec.get("subscriptions"), "stale": doc.get("stale")}, doc
    except UpstreamError as exc:
        return {"error": str(exc)}, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/gateway.json")
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()
    cfg = Config(args.config).get()
    client, base = GetClient(), cfg["fridge"]["dashboardUrl"].rstrip("/")

    before, _ = bridge_health(client, base)
    print("existing bridge BEFORE:", json.dumps(before))

    conf = Config(args.config)
    direct_cfg = dict(cfg["decsDirect"], credentialsFile=str(conf.resolve(cfg["decsDirect"]["credentialsFile"])))
    direct = DecsDirect(direct_cfg, HealthBoard())
    started = time.time()
    direct.start()
    during = None
    while time.time() - started < args.timeout and direct.cycles < args.cycles and direct.state not in ("error", "unavailable", "rejected"):
        time.sleep(1)
        if during is None and direct.cycles >= 1:
            during, _ = bridge_health(client, base)
            print("existing bridge DURING:", json.dumps(during))
    records = direct.snapshot()
    state, error, last = direct.state, direct.error, direct.last_cycle
    direct.stop()
    time.sleep(3)
    after, status_doc = bridge_health(client, base)
    print("existing bridge AFTER: ", json.dumps(after))
    print("direct session:", json.dumps({"state": state, "error": error, "cycles": direct.cycles, "lastCycle": last}))

    failed = sorted(u for u, item in records.items() if item.get("error"))
    print("reads ok: %d / %d" % (len(records) - len(failed), len(records)))
    if failed:
        print("failed:", json.dumps({u: records[u]["error"] for u in failed}, indent=1))
    for key, uri in mapping.SESSION_URIS.items():
        print("session-manager %s = %s" % (key, json.dumps(records.get(uri, {}).get("record"))))

    snap = R.build_snapshot(records, None, fridge_source="decs-direct")
    ref = R.build_snapshot(status_doc["records"], None) if status_doc else None
    print("\n%-12s %-16s %-16s" % ("channel", "direct", "dashboard"))
    for group in ("temperatures", "pressures", "heaters"):
        for k, v in snap[group].items():
            print("%-12s %-16s %-16s" % (k, v["value"], ref[group][k]["value"] if ref else "-"))
    mism = []
    for group in ("valves", "pumps", "switches"):
        for k, v in snap[group].items():
            r = ref[group][k]["actual"] if ref else None
            print("%-12s %-16s %-16s" % (k, v["actual"], r))
            if ref and r != v["actual"]:
                mism.append(k)
    print("fridge (direct): %s / %s  uiState=%s" % (snap["fridge"]["major"], snap["fridge"]["minor"], snap["fridge"]["uiState"]))
    print("control:", json.dumps(snap.get("control")))
    print("discrete mismatches vs dashboard:", mism or "none")
    ok = state != "error" and len(failed) < len(records) and not after.get("error") and after.get("state") == "recording"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
