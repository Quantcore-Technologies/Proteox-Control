"""Configuration: defaults, validation, atomic save, and the whitelisted settings update."""
import copy
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .http_client import check_url
from .catalog import DEFAULT_VIEWS, validate_views
from .limits import DEFAULT_SETTINGS as LIMIT_DEFAULTS, validate_settings
from .mapping import validate_endpoint_overrides
from . import states as STATES
from .control import DEFAULTS as CONTROL_DEFAULTS, validate as validate_control

# Logging intervals offered to users (seconds): 30s, 1m (default), 5m, 30m, 1h, 3h, 6h, 12h, 24h.
LOG_INTERVALS = (30, 60, 300, 1800, 3600, 10800, 21600, 43200, 86400)

DEFAULTS = {
    # Which fridge this instance serves. The profile JSON holds the name, default API addresses,
    # DECS endpoint names and default ranges for that system (e.g. systems/proteox.json, systems/athena.json).
    "system": {"profile": "systems/proteox.json", "name": "Proteox", "model": ""},
    "server": {
        "host": "127.0.0.1",
        "port": 8097,
        "corsOrigins": [],
        "staticDir": None,
        # Settings login (hash only), written by tools/configure.py --set-user.
        "usersFile": "../.private/users.json",
    },
    "fridge": {
        # Existing Proteox Dashboard (primary). All requests are GET.
        "dashboardUrl": "http://130.209.177.88:8088",
        # Existing Django/PostgreSQL measurement API (history, 30 days of 1-minute summaries).
        "historyApiUrl": "http://130.209.177.88:8090",
        "timeoutSeconds": 6,
    },
    "decsDirect": {
        # Own read-only DECS connection:
        #   "off"      never connect
        #   "failover" full reads only while the SD2 dashboard is down; otherwise reads just what the
        #              dashboard lacks (PTR compressor water/helium, UPS, session, added view data)
        #   "always"   run continuously and fill values the dashboard lacks
        #   "primary"  read DECS directly; use the dashboard only while DECS is unreachable (other PC)
        "mode": "failover",
        "routerUrl": "ws://192.168.1.254:8080/ws",
        "realm": "ucss",
        # KEY=VALUE file with WAMP_USER / WAMP_USER_SECRET (the existing bridge's credentials).
        "credentialsFile": "C:/Users/weideslab-admin/Documents/Proteox Dashboard/.private/decsvisa.env",
        "pollSeconds": 10,
        "callTimeoutSeconds": 4,
        "releaseAfterSeconds": 300,
        # failover/always: also read every mapped channel and let this gateway's own DECS value win
        # any conflict with the SD2 dashboard (e.g. 3CL-PG-01). false = read only what it lacks.
        "preferOwn": True,
    },
    "water": {
        # Tried in order. "pi" = the Raspberry Pi sensor server; "relay" = PC2 relay; "dashboard" = 8088 cache.
        "order": ["pi", "relay", "dashboard"],
        "piUrl": "http://10.22.197.212",
        "relayUrl": "http://weideslab-PC2.eng-ad.gla.ac.uk:8089/v1/chilled-water",
        "timeoutSeconds": 4,
    },
    "live": {"refreshSeconds": 5, "staleSeconds": 30, "failuresBeforeDown": 3},
    "logging": {"intervalSeconds": 60, "retentionDays": 400, "database": "data/fridge-gateway.sqlite3"},
    # Operating limits + status colours (defaults from the Proteox manual, see limits.py).
    "limits": LIMIT_DEFAULTS,
    # Extra DECS data shown in the views (panels / 3D pins); chosen in Settings from the catalogue.
    "views": DEFAULT_VIEWS,
    # Corrections to DECS endpoint / sensor names: {id: {"uri": ..., "visa": ...}} (Settings).
    "endpoints": {},
    # State logic (config/states/<fridge>.json): changed setpoints and fitted options only (Settings > State matrix).
    "states": {"setpoints": {}, "options": {}},
    # UI display preferences: label style, significant figures for temperatures, theme.
    "display": {"labels": "friendly", "tempDigits": 3, "theme": "light"},
    # Operating the fridge (control.py). Off by default; set only by hand in gateway.json, never from the dashboard.
    "control": CONTROL_DEFAULTS,
}

EDITABLE = {
    ("fridge", "dashboardUrl"): "url",
    ("fridge", "historyApiUrl"): "url",
    ("water", "piUrl"): "url",
    ("water", "relayUrl"): "url",
    ("water", "order"): "water_order",
    ("decsDirect", "routerUrl"): "ws_url",
    ("decsDirect", "realm"): "realm",
    ("decsDirect", "mode"): "decs_mode",
    ("decsDirect", "preferOwn"): "bool",
    ("logging", "intervalSeconds"): "interval",
    ("live", "refreshSeconds"): "refresh",
    ("display", "labels"): "labels",
    ("display", "tempDigits"): "digits",
    ("display", "theme"): "theme",
}
PROFILE_SECTIONS = ("fridge", "water", "decsDirect", "live", "views")


# Endpoints shown in the settings dialog (each can be edited as a URL or as host + port and checked).
ENDPOINTS = [
    {"id": "dashboard", "label": "Proteox dashboard API (fridge)", "section": "fridge", "key": "dashboardUrl"},
    {"id": "historyApi", "label": "Proteox history API (fridge)", "section": "fridge", "key": "historyApiUrl"},
    {"id": "decsRouter", "label": "DECS router (fridge, direct)", "section": "decsDirect", "key": "routerUrl"},
    {"id": "waterPi", "label": "Chilled-water sensor (Pi)", "section": "water", "key": "piUrl"},
    {"id": "waterRelay", "label": "Chilled-water relay (PC2)", "section": "water", "key": "relayUrl"},
]
_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")


def with_host_port(url, host=None, port=None):
    """Return ``url`` with its host and/or port replaced (scheme and path kept)."""
    parts = urlsplit(url)
    host = parts.hostname if host in (None, "") else str(host).strip()
    if not _HOST.match(host or ""):
        raise ValueError("invalid host name or IP address")
    if port in (None, ""):
        port = parts.port
    elif type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("port must be an integer 1..65535")
    netloc = host + (":%d" % port if port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))


def endpoint_view(cfg):
    out = []
    for e in ENDPOINTS:
        url = cfg[e["section"]][e["key"]]
        parts = urlsplit(url)
        out.append(dict(e, url=url, host=parts.hostname,
                        port=parts.port or (443 if parts.scheme in ("https", "wss") else 80)))
    return out


def _merge(base, override):
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _validate_value(kind, value):
    if kind == "url":
        if not isinstance(value, str):
            raise ValueError("expected a URL string")
        return check_url(value.strip().rstrip("/"))
    if kind == "ws_url":
        if not isinstance(value, str) or not value.startswith(("ws://", "wss://")) \
                or not urlsplit(value).hostname or "@" in value:
            raise ValueError("router URL must look like ws://host:port/ws")
        return value.strip()
    if kind == "realm":
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
            raise ValueError("realm must be 1-64 letters, digits, _ . -")
        return value
    if kind == "water_order":
        if not isinstance(value, list) or not value or any(v not in ("pi", "relay", "dashboard") for v in value) \
                or len(set(value)) != len(value):
            raise ValueError("order must be a list drawn from pi, relay, dashboard")
        return value
    if kind == "decs_mode":
        if value not in ("off", "failover", "always", "primary"):
            raise ValueError("mode must be off, failover, always or primary")
        return value
    if kind == "interval":
        if value not in LOG_INTERVALS:
            raise ValueError("intervalSeconds must be one of %s" % (LOG_INTERVALS,))
        return value
    if kind == "labels":
        if value not in ("friendly", "technical"):
            raise ValueError("labels must be friendly or technical")
        return value
    if kind == "digits":
        if value not in (0, 2, 3, 4, 5):
            raise ValueError("tempDigits must be 0 (as received) or 2..5 significant figures")
        return value
    if kind == "bool":
        if type(value) is not bool:
            raise ValueError("expected true or false")
        return value
    if kind == "theme":
        if value not in ("light", "dark"):
            raise ValueError("theme must be light or dark")
        return value
    if kind == "refresh":
        if type(value) is not int or not 2 <= value <= 300:
            raise ValueError("refreshSeconds must be an integer 2..300")
        return value
    raise ValueError("unsupported setting")


def validate(cfg):
    for (section, key), kind in EDITABLE.items():
        _validate_value(kind, cfg[section][key])
    cfg["limits"] = validate_settings(cfg.get("limits") or {})
    cfg["views"] = validate_views(cfg.get("views") or {"extra": []})
    cfg["endpoints"] = {k: v for k, v in validate_endpoint_overrides(cfg.get("endpoints") or {}).items() if v}
    cfg["control"] = validate_control(cfg.get("control") or {})
    port = cfg["server"]["port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("server.port must be 1..65535")
    return cfg


class Config:
    """Thread-safe config holder backed by a JSON file."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        data = {}
        if self.path and self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        self.base_dir = self.path.parent if self.path else Path.cwd()
        # System profile layer: DEFAULTS <- profile (this fridge) <- gateway.json (this install).
        self.profile, self.profile_endpoints, self.profile_limits = {}, {}, {}
        self.flow_model_path = None
        prof_rel = (data.get("system") or {}).get("profile", DEFAULTS["system"]["profile"])
        prof_path = self.resolve(prof_rel) if prof_rel else None
        if prof_path and prof_path.exists():
            self.profile = json.loads(prof_path.read_text(encoding="utf-8-sig"))
            self.profile_endpoints = validate_endpoint_overrides(self.profile.get("endpoints") or {})
            self.profile_limits = self.profile.get("limitDefaults") or {}
            if self.profile.get("flowModel"):   # gas-flow graph for the schematic / 3D (relative to the profile)
                self.flow_model_path = (prof_path.parent / self.profile["flowModel"]).resolve()
        # Recognisable states, procedures and setpoints of this fridge (relative to the profile).
        self.state_model = None
        if prof_path and self.profile.get("stateModel"):
            p = (prof_path.parent / self.profile["stateModel"]).resolve()
            if p.exists():
                self.state_model = STATES.load(p)
        base = _merge(DEFAULTS, {k: v for k, v in self.profile.items() if k in PROFILE_SECTIONS})
        base["system"] = dict(base["system"], name=self.profile.get("name", base["system"]["name"]),
                              model=self.profile.get("model", ""), profile=prof_rel)
        merged = _merge(base, data)
        known = self.state_model or {}   # a setpoint the current state file no longer has is dropped, not fatal
        merged["states"] = STATES.validate_overrides(self.state_model, {
            kind: {k: v for k, v in (merged["states"].get(kind) or {}).items() if k in known.get(kind, {})}
            for kind in ("setpoints", "options")})
        self._data = validate(merged)
        self._data["system"].update(name=self.profile.get("name", self._data["system"]["name"]),
                                    model=self.profile.get("model", self._data["system"].get("model", "")))

    def get(self):
        with self._lock:
            return copy.deepcopy(self._data)

    def section(self, name):
        with self._lock:
            return copy.deepcopy(self._data[name])

    def resolve(self, relative):
        p = Path(relative)
        return p if p.is_absolute() else (self.base_dir / p)

    def public(self):
        """Config safe to show to any viewer (no credentials are ever stored here; path is kept)."""
        return self.get()

    def update(self, changes):
        """Apply a whitelisted settings change. ``changes`` is {section: {key: value}}."""
        if not isinstance(changes, dict):
            raise ValueError("expected a JSON object")
        applied = {}
        for section, values in changes.items():
            if not isinstance(values, dict):
                raise ValueError("expected {section: {key: value}}")
            if section == "endpoints":
                merged = dict(self.section("endpoints"))
                for k, v in validate_endpoint_overrides(values).items():
                    if v is None:
                        merged.pop(k, None)   # null = back to the profile / default name
                    else:
                        merged[k] = dict(merged.get(k, {}), **v)
                applied[("endpoints", None)] = merged
                continue
            if section == "states":   # partial: null puts a setpoint or option back to its default
                cur = self.section("states")
                applied[("states", None)] = STATES.validate_overrides(self.state_model, {
                    kind: dict(cur[kind], **(values.get(kind) or {})) for kind in ("setpoints", "options")}
                    if not set(values) - {"setpoints", "options"} else values)
                continue
            if section == "views":
                applied[("views", None)] = validate_views(dict(self.section("views"), **values))   # partial: extra and/or hidden
                continue
            if section == "limits":
                # Partial update: colours merge, overrides replace per channel, rest set directly.
                new = self.section("limits")
                for key, value in values.items():
                    if key == "colors" and isinstance(value, dict):
                        new["colors"] = dict(new["colors"], **value)
                    elif key == "overrides" and isinstance(value, dict):
                        merged = dict(new["overrides"])
                        for ch, spec in value.items():
                            if spec is None:
                                merged.pop(ch, None)   # null resets a channel to the manual default
                            else:
                                merged[ch] = spec
                        new["overrides"] = merged
                    else:
                        new[key] = value
                applied[("limits", None)] = validate_settings(new)
                continue
            for key, value in values.items():
                kind = EDITABLE.get((section, key))
                if not kind:
                    raise ValueError("%s.%s is not editable" % (section, key))
                if isinstance(value, dict) and kind in ("url", "ws_url"):
                    if set(value) - {"host", "port"}:
                        raise ValueError("use {\"host\": ..., \"port\": ...} or a full URL")
                    value = with_host_port(self.section(section)[key], value.get("host"), value.get("port"))
                applied[(section, key)] = _validate_value(kind, value)
        with self._lock:
            for (section, key), value in applied.items():
                if key is None:
                    self._data[section] = value
                else:
                    self._data[section][key] = value
            snapshot = copy.deepcopy(self._data)
        if self.path:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        return {(k[0] if k[1] is None else "%s.%s" % k): v for k, v in applied.items()}
