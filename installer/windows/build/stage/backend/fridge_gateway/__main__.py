"""Entry point: python -m fridge_gateway --config config/gateway.json"""
import argparse
import json
import logging
import signal
import sys
import threading

from .api import serve
from .config import Config
from .gateway import Gateway


def main(argv=None):
    p = argparse.ArgumentParser(prog="fridge_gateway", description="Read-only Proteox fridge gateway")
    p.add_argument("--config", default="config/gateway.json")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--once", action="store_true", help="run one refresh, print a summary and exit")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = Config(args.config)
    gateway = Gateway(config)
    if args.once:
        snap = gateway.refresh()
        summary = {
            "source": snap["source"], "fridge": {k: snap["fridge"][k] for k in ("major", "minor", "uiState", "health")},
            "temperatures_K": {k: v["value"] for k, v in snap["temperatures"].items()},
            "pressures_Pa": {k: v["value"] for k, v in snap["pressures"].items()},
            "valves": {k: v["actual"] for k, v in snap["valves"].items()},
            "pumps": {k: v["actual"] for k, v in snap["pumps"].items()},
            "heaters_W": {k: v["value"] for k, v in snap["heaters"].items()},
            "cooler": snap["cooler"]["state"], "water": snap.get("water"),
            "health": {k: v["state"] for k, v in gateway.health.as_dict().items()},
        }
        print(json.dumps(summary, indent=2))
        gateway.stop()
        return 0

    srv_cfg = config.section("server")
    host, port = args.host or srv_cfg["host"], args.port or srv_cfg["port"]
    gateway.start()
    server = serve(gateway, host, port)
    logging.info("fridge-gateway listening on http://%s:%s (read-only)", host, port)

    def shutdown(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, shutdown)
    try:
        server.serve_forever()
    finally:
        gateway.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
