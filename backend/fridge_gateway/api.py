"""HTTP API served to the dashboards.

Reads: GET/HEAD for everything. POST /api/config changes *this service's own* settings (upstream
URLs, logging interval, panels, limits). POST /api/control/* operates the fridge through control.py,
only when control.enabled is set in gateway.json. Both need the settings login (auth.py: POST /api/login).
"""
import json
import mimetypes
import os
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, catalog, limits, mapping, states
from .auth import Auth, LoginError
from .checks import run_check
from .config import LOG_INTERVALS, endpoint_view
from .control import ControlError
from .decs_records import now_ms
from .gateway import RANGES
from .http_client import UpstreamError

# Explicit types: the Windows registry can map .js to text/plain, which nosniff would block.
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
                ".ico": "image/x-icon", ".otf": "font/otf", ".ttf": "font/ttf", ".woff": "font/woff",
                ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}
MAX_BODY = 16 * 1024
CONTROL_POSTS = ("/api/control/claim", "/api/control/release", "/api/control/command")


def make_handler(gateway):
    config = gateway.config
    auth = Auth(config.resolve(config.section("server")["usersFile"]))

    class Handler(BaseHTTPRequestHandler):
        server_version = "fridge-gateway/" + __version__
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet access log
            pass

        # ---- helpers -----------------------------------------------------------------
        def _cors(self):
            origin = self.headers.get("Origin")
            allowed = config.section("server")["corsOrigins"]
            if origin and (origin in allowed or "*" in allowed):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")

        def _send(self, status, payload, ctype="application/json; charset=utf-8", head=False, cache="no-store"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self._cors()
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _error(self, status, message, head=False):
            self._send(status, {"error": message}, head=head)

        def _query(self):
            q = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            return {k: v[-1] for k, v in q.items()}

        # ---- verbs -------------------------------------------------------------------
        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self):
            self.do_GET(head=True)

        def do_GET(self, head=False):
            path = urlsplit(self.path).path
            route = {
                "/healthz": self.get_healthz, "/api": self.get_index, "/api/": self.get_index,
                "/api/live": self.get_live, "/api/channels": self.get_channels, "/api/health": self.get_health,
                "/api/history": self.get_history, "/api/events": self.get_events,
                "/api/state-changes": self.get_state_changes, "/api/config": self.get_config, "/api/session": self.get_session,
                "/api/limits": self.get_limits, "/api/decs-catalog": self.get_catalog, "/api/endpoints": self.get_endpoints, "/api/states": self.get_states, "/api/flow-model": self.get_flow_model,
                "/api/control": self.get_control,
            }.get(path)
            try:
                if route:
                    return route(head)
                return self.get_static(path, head)
            except ValueError as exc:
                return self._error(400, str(exc), head)
            except UpstreamError as exc:
                return self._error(502, "upstream: %s" % exc, head)

        def _read_body(self):
            """Read the request body before replying (an unread body resets the connection on
            Windows). Oversized bodies are not read; the connection is closed instead."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY:
                self.close_connection = True
                return None
            return self.rfile.read(length) if length else b""

        def _address(self):
            """Browser address for the wrong-password limit. The port-80 front (this PC) adds it last in the header."""
            peer = self.client_address[0]
            fwd = self.headers.get("X-Forwarded-For", "")
            return fwd.split(",")[-1].strip()[:64] if fwd and peer in ("127.0.0.1", "::1") else peer

        def do_POST(self):
            path = urlsplit(self.path).path
            raw = self._read_body()
            if path not in ("/api/config", "/api/config/check", "/api/login", "/api/logout") + CONTROL_POSTS:
                return self._error(405, "not a POST endpoint")
            bearer = self.headers.get("Authorization", "")
            if path == "/api/logout":
                auth.logout(bearer)
                return self._send(200, {"user": None})
            user = auth.user(bearer)
            if path != "/api/login" and not user:
                return self._error(401, "Log in to operate the fridge" if path in CONTROL_POSTS else "Log in to change settings")
            if not raw:
                return self._error(400, "JSON body required (max 16 KB)")
            try:
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise ValueError("expected a JSON object")
                if path == "/api/login":
                    try:
                        token, user = auth.login(body.get("user"), body.get("password"), self._address())
                    except LoginError as exc:
                        return self._error(exc.status, str(exc))
                    return self._send(200, {"token": token, "user": user})
                if path == "/api/config/check":
                    return self._send(200, run_check(gateway, body))
                if path in CONTROL_POSTS:
                    return self.post_control(path, user, body)
                applied = config.update(body)
            except ValueError as exc:
                return self._error(400, str(exc))
            gateway.apply_config()
            return self._send(200, {"applied": applied, "config": config.public(),
                                    "endpoints": endpoint_view(config.get())})

        def post_control(self, path, user, body):
            ctl = gateway.control
            try:
                if path == "/api/control/claim":
                    return self._send(200, {"control": ctl.claim(user)})
                if path == "/api/control/release":
                    return self._send(200, {"control": ctl.release(user)})
                out = ctl.command(user, body)
                return self._send(200, {"done": out, "control": ctl.status()})
            except ControlError as exc:
                return self._send(exc.status, dict({"error": str(exc), "control": ctl.status()}, **exc.extra))
            except PermissionError as exc:   # a URI outside the control allowlist: never sent
                return self._error(403, str(exc))

        def get_control(self, head):
            q = self._query()
            try:
                limit = max(1, min(1000, int(q.get("limit", "100"))))
            except ValueError:
                raise ValueError("limit must be an integer") from None
            rows = gateway.store.control_log(limit)
            self._send(200, {"control": gateway.control.status(),
                             "log": [dict(t=t, user=u, device=d, action=a, value=v, ok=bool(ok), detail=x)
                                     for t, u, d, a, v, ok, x in rows]}, head=head)

        def do_PUT(self):
            self._read_body()
            self._error(405, "not supported")

        do_DELETE = do_PATCH = do_PUT

        # ---- routes ------------------------------------------------------------------
        def get_index(self, head):
            self._send(200, {
                "name": "fridge-gateway", "version": __version__, "readOnly": not config.section("control")["enabled"],
                "endpoints": {
                    "GET /api/live": "Unified latest snapshot (temperatures, pressures, valves, pumps, heaters, fridge state, water)",
                    "GET /api/channels": "Channel catalogue and upstream mapping",
                    "GET /api/history?channel=&range=|start_ms=&end_ms=&source=auto|upstream|local": "Time series",
                    "GET /api/events?group=&device=&limit=": "DECS equipment changes (from the dashboard recorder)",
                    "GET /api/state-changes?range=": "State changes observed by this service",
                    "GET /api/health": "Health of every upstream source",
                    "GET /api/config": "Current settings",
                    "GET /api/decs-catalog?q=&limit=": "Readable DECS endpoints from the manual (for adding data to views)",
                    "GET /api/flow-model": "Gas-flow graph of this fridge (edges, valves, pumps, sources, sinks)",
                    "GET /api/endpoints": "Endpoint names in use (profile + corrections) and what each returns",
                    "GET /api/limits": "Operating limits per channel (manual defaults + overrides), colours, active profile",
                    "POST /api/config": "Change this service's settings (needs the settings login)",
                    "POST /api/login": "{user, password} -> session token for the settings of this gateway",
                    "GET /api/states": "Recognisable states, procedures and setpoints in use (live result: stateLogic in /api/live)",
                    "GET /api/session": "Who is logged in",
                    "GET /api/control?limit=": "Control status (enabled, who holds it, locked devices) and the command log",
                    "POST /api/control/claim": "{} -> claim control of DECS for the logged-in user (control.enabled only)",
                    "POST /api/control/release": "{} -> give control back to DECS",
                    "POST /api/control/command": "{device, action, value|seconds, confirm} -> valve open/close/pulse, "
                                                 "pump on/off, heater power/loop/off, fridge state",
                    "POST /api/config/check": "Test an endpoint before saving: {target, url | host+port[, login]}",
                    "GET /healthz": "Service liveness",
                },
                "ranges": list(RANGES), "logIntervals": LOG_INTERVALS}, head=head)

        def get_healthz(self, head):
            snap = gateway.snapshot()
            live = bool(snap) and not snap.get("stale") and now_ms() - snap["generatedAt"] < 60000
            self._send(200 if live else 503, {"service": "ok", "version": __version__, "live": live,
                                              "source": (snap or {}).get("source"),
                                              "generatedAt": (snap or {}).get("generatedAt")}, head=head)

        def get_live(self, head):
            snap = gateway.snapshot()
            if not snap:
                return self._error(503, "no data yet", head)
            self._send(200, snap, head=head)

        def get_channels(self, head):
            self._send(200, {
                "numeric": list(mapping.CHANNELS.values()),
                "temperatures": [dict(id=i, label=l, upstreamSensor=v, decsUri=u) for i, l, v, u in mapping.TEMPERATURES],
                "pressures": [dict(id=i, label=l, upstreamSensor=v, decsUri=u) for i, l, v, u in mapping.PRESSURES],
                "heaters": [dict(id=i, label=l, upstreamSensor=v, decsUri=p, setpointUri=s) for i, l, v, p, s in mapping.HEATERS],
                "valves": [dict(id=i, decsUri=b + ".state") for i, b in mapping.VALVES],
                "switches": [dict(id=i, decsUri=b + ".state") for i, b in mapping.SWITCHES],
                "pumps": [dict(id=i, label=l, decsUri=b + ".state", runtimeSensor=r, serviceSensor=s, runtimeUri=ru,
                               serviceDueHours=d) for i, l, b, r, s, ru, d in mapping.PUMPS],
                "manualValves": mapping.MANUAL_VALVES,
                "water": [dict(id=i, label=l, upstreamSensor=s) for i, l, s in mapping.WATER],
            }, head=head)

        def get_health(self, head):
            snap = gateway.snapshot() or {}
            direct = gateway.direct
            self._send(200, {
                "generatedAt": now_ms(), "activeSource": snap.get("source"),
                "sources": gateway.health.as_dict(),
                "decsDirect": {"mode": config.section("decsDirect")["mode"], "state": direct.state if direct else None,
                               "error": direct.error if direct else None,
                               "cycles": direct.cycles if direct else 0,
                               "lastCycle": direct.last_cycle if direct else None,
                               "autobahnInstalled": direct.available() if direct else None},
                "store": gateway.store.stats(),
                "recentTransitions": [dict(t=t, source=s, before=b, after=a, detail=d)
                                      for t, s, b, a, d in gateway.store.health_events(20)],
            }, head=head)

        def _window(self, q):
            if "range" in q:
                if q["range"] not in RANGES:
                    raise ValueError("range must be one of %s" % ", ".join(RANGES))
                end = now_ms()
                return end - RANGES[q["range"]] * 1000, end
            try:
                return int(q["start_ms"]), int(q["end_ms"])
            except (KeyError, ValueError):
                raise ValueError("give range=<%s> or start_ms & end_ms" % "|".join(RANGES)) from None

        def get_history(self, head):
            q = self._query()
            source = q.get("source", "auto")
            if source not in ("auto", "upstream", "local"):
                raise ValueError("source must be auto, upstream or local")
            start, end = self._window(q)
            self._send(200, gateway.history(q.get("channel", ""), start, end, source), head=head)

        def get_events(self, head):
            q = self._query()
            data, _ = gateway.dashboard.steps(q.get("group", "operations"), q.get("device") or None,
                                              int(q.get("limit", "50")))
            changes = [{k: c.get(k) for k in ("t", "utc", "device", "name", "group", "action", "from", "to",
                                              "fridge", "type", "method")} for c in data.get("changes", [])]
            self._send(200, {"changes": changes, "coverage": data.get("coverage"), "source": "proteox-dashboard"}, head=head)

        def get_state_changes(self, head):
            q = self._query()
            start, end = self._window(q) if ("range" in q or "start_ms" in q) else (now_ms() - 86400000, now_ms())
            rows = gateway.store.state_changes(start, end)
            self._send(200, {"changes": [dict(t=t, channel=c, before=b, after=a, source=s) for t, c, b, a, s in rows]},
                       head=head)

        def get_flow_model(self, head):
            p = config.flow_model_path
            if not p or not p.is_file():
                return self._error(404, "no flow model in this system profile", head)
            self._send(200, json.loads(p.read_text(encoding="utf-8")), head=head)

        def get_endpoints(self, head):
            self._send(200, {"system": config.section("system"), "endpoints": gateway.endpoint_table(),
                             "note": "Names only. Edit uri (DECS) or visa (dashboard sensor id) via POST /api/config "
                                     "{\"endpoints\": {id: {\"uri\": ...}}}; null restores the default."}, head=head)

        def get_catalog(self, head):
            q = self._query()
            try:
                limit = int(q.get("limit", "60"))
            except ValueError:
                raise ValueError("limit must be an integer") from None
            snap = gateway.snapshot() or {}
            self._send(200, {"source": "Proteox System Manual MAN-NS-0002 rev H, Components APIs; getters (E) and "
                                       "hybrids (H, read without parameters) only",
                             "total": len(catalog.CATALOG), "panels": catalog.PANELS, "anchors3d": catalog.ANCHORS_3D,
                             "views": config.section("views"), "extra": snap.get("extra", []),
                             "entries": catalog.search(q.get("q", ""), limit)}, head=head)

        def get_limits(self, head):
            settings = config.section("limits")
            snap = gateway.snapshot() or {}
            self._send(200, {
                "activeProfile": (snap.get("limits") or {}).get("profile"),
                "settings": settings, "channels": limits.effective(settings),
                "model": "value inside optimal = ok; inside alarm but outside optimal = warn; outside alarm = alarm; "
                         "outside sensorRange = range. null = unbounded.",
                "source": "Proteox System Manual MAN-NS-0002 rev H (manual-api-values.pdf); entries with derived=true "
                          "are engineering margins around a manual figure, to be tuned.",
            }, head=head)

        def get_config(self, head):
            self._send(200, {"config": config.public(), "endpoints": endpoint_view(config.get()),
                             "editable": bool(auth.user(self.headers.get("Authorization", ""))), "loginConfigured": auth.configured(),
                             "decsModes": ["off", "failover", "always", "primary"],
                             "logIntervals": LOG_INTERVALS}, head=head)

        def get_states(self, head):
            if not config.state_model:
                return self._error(404, "no state model in this system profile", head)
            sp, opts = states.effective(config.state_model, config.section("states"))
            self._send(200, {"model": config.state_model, "setpoints": sp, "options": opts}, head=head)

        def get_session(self, head):
            self._send(200, {"user": auth.user(self.headers.get("Authorization", "")), "loginConfigured": auth.configured()}, head=head)

        def _redirect(self, location, code=302):
            self.send_response(code)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def get_static(self, path, head):
            root = config.section("server").get("staticDir")
            if not root:
                return self._error(404, "not found", head)
            if path == "/proteox-control" or path.startswith("/proteox-control/"):   # address before 1.1
                query = urlsplit(self.path).query
                return self._redirect("/" + path[len("/proteox-control/"):] + ("?" + query if query else ""))
            base = config.resolve(root).resolve()
            target = (base / unquote(path).lstrip("/")).resolve()
            if base not in target.parents and target != base:
                return self._error(404, "not found", head)
            if target.is_dir():
                if not path.endswith("/"):  # relative asset URLs need the trailing slash
                    return self._redirect(path + "/", 301)
                target = target / "index.html"
            if not target.is_file():
                return self._error(404, "not found", head)
            ctype = STATIC_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] \
                or "application/octet-stream"
            self._send(200, target.read_bytes(), ctype, head, cache="no-cache")

    return Handler


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second process bind the same port silently (two gateways
    # answering at random). Use exclusive binding there so a second start fails loudly.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    # Waiting connections. The default (5) refuses some of a page's ~30 files when several PCs open it at once.
    request_queue_size = 128

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):   # a browser that navigated away is not an error
            super().handle_error(request, client_address)

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(gateway, host, port):
    return _Server((host, port), make_handler(gateway))
