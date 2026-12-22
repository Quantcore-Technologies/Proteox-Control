"""One-shot read of the PTR compressor getters (manual pp.381-384) to see which exist here.

Opens one read-only DECS session, calls each allowlisted PTR getter once (no arguments),
prints the raw records, then leaves.   python tools/ptr_probe.py --config config/gateway.json
"""
import argparse
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fridge_gateway import mapping  # noqa: E402
from fridge_gateway.config import Config  # noqa: E402
from fridge_gateway.decs_direct import _run_session, _session_class, read_credentials  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--config", default="config/gateway.json")
args = ap.parse_args()
conf = Config(args.config)
cfg = conf.section("decsDirect")
user, secret = read_credentials(conf.resolve(cfg["credentialsFile"]))
uris = [u for _, _, u, _ in mapping.PTR_TELEMETRY] + [
    mapping.PTR_BASE + ".rag_status", mapping.PROTEOX + "3CL_PTR.rag_status", mapping.PTR_BASE + ".state"]
out = {}


async def on_join(session):
    for uri in uris:
        try:
            out[uri] = {"record": await session.read(uri, 4)}
        except Exception as exc:
            out[uri] = {"error": getattr(exc, "error", type(exc).__name__)}

t = threading.Thread(target=lambda: _run_session(cfg["routerUrl"], cfg["realm"], _session_class(user, secret, on_join)), daemon=True)
t.start()
t.join(60)
print(json.dumps(out, indent=1))
