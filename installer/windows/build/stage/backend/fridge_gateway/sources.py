"""Upstream sources. Every method here is a read: HTTP GET only."""
import math
import re
import statistics

from .decs_records import now_ms
from .http_client import UpstreamError

STEP_GROUPS = ("equipment", "operations", "physical", "valve", "pump", "heater", "switch", "fridge",
               "request", "health", "all")


class ProteoxDashboard:
    """The existing Proteox Dashboard (port 8088) and its PostgreSQL history API (port 8090)."""

    def __init__(self, client, cfg):
        self.client = client
        self.base = cfg["dashboardUrl"].rstrip("/")
        self.api = cfg["historyApiUrl"].rstrip("/")
        self.timeout = cfg.get("timeoutSeconds", 6)

    def latest(self):
        data, ms = self.client.get_json(self.base + "/api/latest", timeout=self.timeout)
        if not isinstance(data, dict) or not isinstance(data.get("readings"), list):
            raise UpstreamError("unexpected /api/latest payload")
        return data, ms

    def decs_status(self):
        data, ms = self.client.get_json(self.base + "/api/decs-status", timeout=self.timeout)
        if not isinstance(data, dict) or not isinstance(data.get("records"), dict):
            raise UpstreamError("unexpected /api/decs-status payload")
        return data, ms

    def health(self):
        return self.client.get_json(self.base + "/healthz", timeout=self.timeout)

    def history_health(self):
        return self.client.get_json(self.api + "/healthz", timeout=self.timeout)

    def steps(self, group="operations", device=None, limit=50, start_ms=None, end_ms=None):
        if group not in STEP_GROUPS:
            raise ValueError("unsupported group")
        params = {"group": group, "limit": max(1, min(500, int(limit))), "sort": "desc"}
        if device:
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{1,15}", device):
                raise ValueError("invalid device")
            params["device"] = device
        if start_ms is not None and end_ms is not None:
            params.update(start_ms=int(start_ms), end_ms=int(end_ms))
        return self.client.get_json(self.base + "/api/decs-steps", params=params, timeout=self.timeout)

    def data(self, sensor, start_ms, end_ms, resolution, max_pages=12):
        """Page through 8090 /api/v1/data (max 30-day window, 5000 rows/page)."""
        fields = "timestamp_ms,value,valid" if resolution == "raw" else \
            "timestamp_ms,first,minimum,maximum,last,valid_count,has_gap"
        params = {"sensor": sensor, "start_ms": int(start_ms), "end_ms": int(end_ms),
                  "resolution": resolution, "fields": fields, "limit": 5000}
        rows, pages = [], 0
        while pages < max_pages:
            page, _ = self.client.get_json(self.api + "/api/v1/data", params=params, timeout=15)
            rows.extend(page.get("data") or [])
            pages += 1
            cursor = page.get("next_cursor")
            if not cursor:
                return rows, False
            params["cursor"] = cursor
        return rows, True


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def parse_pi_reading(data):
    """Accept the Pi's /api/temperature or the last /api/history record."""
    if isinstance(data, list):
        data = data[-1] if data else None
    if not isinstance(data, dict):
        raise UpstreamError("unexpected chilled-water payload")
    if isinstance(data.get("data"), dict):
        data = data["data"]
    value = next((data[k] for k in ("temperature_c", "temperature", "temp_c", "temp", "celsius")
                  if _number(data.get(k))), None)
    if value is None:
        raise UpstreamError("no temperature in chilled-water payload")
    stamp = next((data[k] for k in ("timestamp", "time", "last_updated", "updated_at") if isinstance(data.get(k), str)), None)
    return value, stamp


class ChilledWater:
    """Chilled-water intake temperature. Tries the Pi, then the PC2 relay (dashboard cache is
    handled by the snapshot builder). Applies the dashboard's median-of-three spike filter."""

    RETRY_DOWN_MS = 60000

    def __init__(self, client, cfg, health):
        self.client = client
        self.cfg = cfg
        self.health = health
        self.samples = []  # (source timestamp text, value)

    def _filter(self, stamp, value):
        if not self.samples or self.samples[-1][0] != stamp or stamp is None:
            self.samples = (self.samples + [(stamp, value)])[-3:]
        vals = [v for _, v in self.samples]
        return statistics.median(vals) if len(vals) == 3 else value, len(vals)

    def from_pi(self):
        base = self.cfg["piUrl"].rstrip("/")
        t = self.cfg.get("timeoutSeconds", 4)
        try:
            data, ms = self.client.get_json(base + "/api/temperature", timeout=t)
            value, stamp = parse_pi_reading(data)
        except UpstreamError as exc:
            if str(exc).startswith("unreachable"):
                raise
            data, ms = self.client.get_json(base + "/api/history", params={"duration": "30min"}, timeout=t)
            value, stamp = parse_pi_reading(data)
        return value, stamp, ms, "unknown"

    def from_relay(self):
        data, ms = self.client.get_json(self.cfg["relayUrl"], timeout=self.cfg.get("timeoutSeconds", 4))
        if not isinstance(data, dict) or not _number(data.get("temperature_c")):
            raise UpstreamError("unexpected relay payload")
        fresh = data.get("freshness") or "unknown"
        return data["temperature_c"], data.get("source_timestamp"), ms, fresh

    def read(self):
        """Return a water reading dict, or None to let the snapshot fall back to the dashboard cache."""
        for name in self.cfg["order"]:
            if name == "dashboard":
                return None
            fetch, url = (self.from_pi, self.cfg["piUrl"]) if name == "pi" else (self.from_relay, self.cfg["relayUrl"])
            h = self.health.source("water:" + name, url)
            if h.state == "down" and now_ms() - (h.last_attempt or 0) < self.RETRY_DOWN_MS:
                continue  # back off from an unreachable source instead of blocking every refresh
            try:
                raw, stamp, ms, freshness = fetch()
            except (UpstreamError, ValueError) as exc:
                h.fail(exc)
                continue
            h.ok(ms)
            value, n = self._filter(stamp, raw)
            return {"value": value, "raw": raw, "unit": "degC", "sourceTimestampText": stamp,
                    "receivedAt": now_ms(), "valid": None, "stale": False, "via": name,
                    "freshness": freshness, "sampleCount": n,
                    "filter": "median of three distinct source samples"}
        return None
