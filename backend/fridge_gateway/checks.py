"""Connection checks for the settings dialog. Every check is read-only (GET, TCP connect, or a
DECS login plus one allowlisted getter) and nothing is saved."""
import time

from . import decs_direct
from .config import ENDPOINTS, _validate_value, with_host_port
from .http_client import UpstreamError
from .sources import parse_pi_reading

KINDS = {"dashboard": "url", "historyApi": "url", "waterPi": "url", "waterRelay": "url", "decsRouter": "ws_url"}


def resolve_target(config, body):
    """Body: {"target": id, "url": ...} or {"target": id, "host": ..., "port": ...}; default = saved URL."""
    target = body.get("target")
    if target not in KINDS:
        raise ValueError("target must be one of %s" % ", ".join(KINDS))
    e = next(x for x in ENDPOINTS if x["id"] == target)
    current = config.section(e["section"])[e["key"]]
    if body.get("url"):
        url = body["url"]
    elif "host" in body or "port" in body:
        url = with_host_port(current, body.get("host"), body.get("port"))
    else:
        url = current
    return target, _validate_value(KINDS[target], url)


def run_check(gateway, body):
    target, url = resolve_target(gateway.config, body)
    client = gateway.client
    started = time.perf_counter()
    out = {"target": target, "url": url, "ok": False}
    try:
        if target == "dashboard":
            latest, _ = client.get_json(url + "/api/latest", timeout=6)
            status, _ = client.get_json(url + "/api/decs-status", timeout=6)
            n = len(latest.get("readings") or [])
            out.update(ok=n > 0 and isinstance(status.get("records"), dict),
                       detail="%d readings, %d DECS records, status %s" % (n, len(status.get("records") or {}),
                                                                         latest.get("status")))
        elif target == "historyApi":
            try:
                h, _ = client.get_json(url + "/healthz", timeout=6)
                out.update(ok=True, detail="database %s, source %s" % (h.get("database"), h.get("source")))
            except UpstreamError as exc:
                if exc.status == 503:
                    out.update(ok=False, detail="reachable, but reports its data source as stale")
                else:
                    raise
        elif target == "waterPi":
            data, _ = client.get_json(url + "/api/temperature", timeout=5)
            value, stamp = parse_pi_reading(data)
            out.update(ok=True, detail="%.2f degC at %s (sensor clock)" % (value, stamp))
        elif target == "waterRelay":
            data, _ = client.get_json(url, timeout=5)
            out.update(ok=isinstance(data.get("temperature_c"), (int, float)),
                       detail="%s degC, freshness %s" % (data.get("temperature_c"), data.get("freshness")))
        elif target == "decsRouter":
            if body.get("login"):
                cfg = gateway.config.section("decsDirect")
                creds = gateway.config.resolve(cfg["credentialsFile"])  # relative paths: config folder
                r = decs_direct.check_router(url, cfg["realm"], creds)
                out.update(ok=r["read"], detail="tcp %s, login %s, control mode %s" % (
                    r["tcp"], r["login"], r.get("controlMode", "?")), error=r.get("error"))
            else:
                host, port = decs_direct.tcp_check(url)
                out.update(ok=True, detail="TCP %s:%s reachable (add \"login\": true to test DECS login)" % (host, port))
    except (UpstreamError, OSError, ValueError) as exc:
        out["error"] = str(exc)
    out["latencyMs"] = round((time.perf_counter() - started) * 1000, 1)
    return out
