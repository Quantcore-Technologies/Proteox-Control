"""Write config/systems/<name>.json: one file per fridge with its name, default API addresses,
DECS endpoint names and default ranges. The gateway loads it via "system.profile".

    python tools/export_system_profile.py proteox
    python tools/export_system_profile.py athena --template      (same layout, addresses to fill in)
"""
import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fridge_gateway import limits, mapping  # noqa: E402
from fridge_gateway.catalog import DEFAULT_VIEWS  # noqa: E402
from fridge_gateway.config import DEFAULTS  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("name")
ap.add_argument("--template", action="store_true", help="placeholder addresses for a new fridge")
args = ap.parse_args()

profile = {
    "name": args.name.capitalize(),
    "model": "Oxford Instruments Proteox (DECS)",
    "fridge": {k: DEFAULTS["fridge"][k] for k in ("dashboardUrl", "historyApiUrl")},
    "decsDirect": {k: DEFAULTS["decsDirect"][k] for k in ("routerUrl", "realm")},
    "water": {k: DEFAULTS["water"][k] for k in ("piUrl", "relayUrl", "order")},
    "views": copy.deepcopy(DEFAULT_VIEWS),
    "endpoints": {k: {x: v[x] for x in ("label", "uri", "visa") if v.get(x) is not None}
                  for k, v in mapping.DEFAULT_ENDPOINTS.items()},
    "limitDefaults": {ch: {k: e[k] for k in ("sensorRange", "profiles", "better", "fill", "source", "derived") if k in e}
                      for ch, e in limits.CODE_DEFAULTS.items()},
    # 3CL flow graph for the P&ID / 3D flow (Athena has the same NT-01 bypass layout).
    "flowModel": "../flow/proteox-3cl.json",
    # Recognisable states, procedures and setpoints for the state panel and the guide.
    "stateModel": "../states/proteox-3cl.json",
}
if args.template:
    profile["fridge"] = {"dashboardUrl": "http://0.0.0.0:8088", "historyApiUrl": "http://0.0.0.0:8090"}
    profile["water"] = {"piUrl": "http://0.0.0.0", "relayUrl": "http://0.0.0.0:8089/v1/chilled-water", "order": ["pi"]}
    profile["_todo"] = ("Template: set the addresses for this fridge, check DECS endpoint names with "
                        "tools/decs_probe.py and Settings > Endpoint names, then tune limitDefaults.")
dest = ROOT / "config" / "systems" / (args.name.lower() + ".json")
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(profile, indent=1), encoding="utf-8")
print("wrote", dest)
