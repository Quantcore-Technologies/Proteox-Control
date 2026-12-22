"""Gateway: keeps the live snapshot fresh, fails over between sources and logs to SQLite."""
import logging
import threading
import time

from . import decs_records as R
from . import mapping
from . import catalog as CAT
from . import limits as LIM
from . import states as STATES
from .control import Controller
from .decs_direct import DecsDirect
from .health import HealthBoard
from .http_client import GetClient, UpstreamError
from .sources import ChilledWater, ProteoxDashboard
from .store import Store

log = logging.getLogger("fridge_gateway")

RANGES = {"15m": 900, "30m": 1800, "1h": 3600, "6h": 21600, "12h": 43200, "24h": 86400,
          "2d": 172800, "7d": 604800, "30d": 2592000}


class Gateway:
    def __init__(self, config, client=None, store=None):
        self.config = config
        cfg = config.get()
        self.client = client or GetClient()
        self.health = HealthBoard(cfg["live"]["failuresBeforeDown"])
        self.store = store or Store(config.resolve(cfg["logging"]["database"]))
        self.state_logic = STATES.StateLogic(self.store)
        self._lock = threading.Lock()
        self._snapshot = None
        self._last_states = None
        self._last_log_ms = 0
        self._last_prune_ms = 0
        self._last_history_check = 0
        self._primary_ok_since = None
        self._last_records, self._last_readings = {}, {}
        self._stop = threading.Event()
        self._thread = None
        self.water = None
        self.direct = None
        # Operating the fridge: off unless control.enabled in gateway.json; its own DECS session, opened on claim.
        self.control = Controller(config, self.snapshot, self.store)
        self.control.on_record = self.fresh_record
        self._fresh, self._fresh_lock = {}, threading.Lock()   # control read-backs: uri -> item
        self._wake = threading.Event()                         # refresh now (after a command)
        self.apply_config()

    # ---- configuration -------------------------------------------------------------------
    def apply_config(self):
        cfg = self.config.get()
        # This fridge's endpoint names (profile) + any corrections made in Settings, and its default ranges.
        mapping.apply_endpoints(self.config.profile_endpoints, cfg["endpoints"])
        LIM.set_base(self.config.profile_limits)
        self.dashboard = ProteoxDashboard(self.client, cfg["fridge"])
        self.health.source("dashboard", self.dashboard.base)
        self.health.source("history-api", self.dashboard.api)
        old = self.water.samples if self.water else []
        self.water = ChilledWater(self.client, cfg["water"], self.health)
        self.water.samples = old
        if self.direct and (self.direct.cfg["routerUrl"] != cfg["decsDirect"]["routerUrl"]
                            or cfg["decsDirect"]["mode"] == "off"):
            self.direct.stop()
            self.direct = None
        direct_cfg = dict(cfg["decsDirect"], credentialsFile=str(self.config.resolve(cfg["decsDirect"]["credentialsFile"])),
                          extraUris=[x["uri"] for x in cfg["views"]["extra"]])
        if self.direct is None:
            self.direct = DecsDirect(direct_cfg, self.health)
        self.direct.cfg = direct_cfg

    # ---- lifecycle -----------------------------------------------------------------------
    def start(self):
        self._thread = threading.Thread(target=self._loop, name="gateway-poller", daemon=True)
        self._thread.start()

    def fresh_record(self, uri, item):
        """A device read back by the control session right after a command: use it and refresh at once."""
        with self._fresh_lock:
            self._fresh[uri] = item
        self._wake.set()

    def _overlay_fresh(self, records, now):
        """Read-backs win over older readings (by DECS's own timestamp) for a minute; then the sources take over."""
        with self._fresh_lock:
            for uri, item in list(self._fresh.items()):
                if now - item["receivedAt"] > 60000:
                    del self._fresh[uri]
                    continue
                cur = records.get(uri) if isinstance(records.get(uri), dict) else None
                a = R.source_ms(item["record"])
                b = R.source_ms(cur["record"]) if cur and isinstance(cur.get("record"), (list, tuple)) else None
                if b is None or (a is not None and a >= b):
                    records[uri] = item

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=15)
        self.control.shutdown()   # gives control back to DECS (after a running pulse has closed its valve)
        if self.direct:
            self.direct.stop()
        self.store.close()

    def _loop(self):
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.refresh()
            except Exception:  # keep the service alive; the error is visible in /api/health
                log.exception("refresh failed")
            wait = self.config.section("live")["refreshSeconds"] - (time.monotonic() - started)
            self._wake.wait(max(0.5, wait))   # set by stop() and by control read-backs
            self._wake.clear()

    # ---- one refresh cycle ---------------------------------------------------------------
    def _transition(self, name, before, after, detail=""):
        if before != after:
            self.store.add_health_event(R.now_ms(), name, before, after, detail)
            log.info("source %s: %s -> %s %s", name, before, after, detail)

    def _fetch_primary(self):
        h = self.health.source("dashboard")
        try:
            latest, ms1 = self.dashboard.latest()
            status, ms2 = self.dashboard.decs_status()
        except (UpstreamError, ValueError) as exc:
            self._transition("dashboard", h.fail(exc), h.state, str(exc))
            return None
        self._transition("dashboard", h.ok(round(ms1 + ms2, 1)), "up")
        return latest, status

    def _direct_policy(self, primary_up):
        mode = self.config.section("decsDirect")["mode"]
        if mode == "off":
            if self.direct.running():
                self.direct.stop()
            return
        if mode == "always" or not primary_up:
            self.direct.cfg["scope"] = "full"
            if not self.direct.running():
                log.warning("starting own read-only DECS connection (mode=%s)", mode)
                self.direct.start()
            self._primary_ok_since = None
            return
        if self.config.section("decsDirect").get("preferOwn", True):
            # own DECS values win conflicts, so read every mapped channel as well
            self.direct.cfg["scope"] = "full"
            if not self.direct.running():
                log.info("starting own read-only DECS session (own values preferred)")
                self.direct.start()
            return
        # failover mode, dashboard healthy: keep a light session for what the dashboard lacks.
        self.direct.cfg["scope"] = "supplement"
        self.direct.cfg["supplementUris"] = self.supplement_uris()
        if self.direct.cfg["supplementUris"] or self.direct.cfg.get("extraUris"):
            if not self.direct.running():
                log.info("starting own read-only DECS session for compressor/UPS/view data")
                self.direct.start()
            return
        now = R.now_ms()
        self._primary_ok_since = self._primary_ok_since or now
        hold = self.config.section("decsDirect")["releaseAfterSeconds"] * 1000
        if self.direct.running() and now - self._primary_ok_since > hold:
            log.info("dashboard healthy for %ss; releasing own DECS connection", hold // 1000)
            self.direct.stop()

    @staticmethod
    def supplement_uris():
        """DECS values the SD2 dashboard does not record (read-only getters)."""
        uris = [u for _, _, u, _ in mapping.PTR_TELEMETRY + mapping.TURBO_TELEMETRY] + list(mapping.UPS_URIS.values()) + list(mapping.SESSION_URIS.values())
        uris.append(mapping.PTR_BASE + ".rag_status")
        return sorted(set(uris))

    def _direct_healthy(self):
        return self.direct.running() and self.direct.health.state == "up" and self.direct.cycles > 0

    def refresh(self):
        cfg = self.config.get()
        now = R.now_ms()
        mode = cfg["decsDirect"]["mode"]
        if mode == "primary":
            # PC with its own route to the DECS router: read DECS directly; the SD2 dashboard
            # is only contacted while the direct session is unhealthy.
            self.direct.cfg["scope"] = "full"
            if not self.direct.running():
                log.warning("starting own read-only DECS connection (mode=primary)")
                self.direct.start()
            primary = None if self._direct_healthy() else self._fetch_primary()
        else:
            primary = self._fetch_primary()
            self._direct_policy(primary is not None or self.health.source("dashboard").state != "down")
        primary_up = primary is not None

        records, latest, fridge_source = {}, None, "none"
        if mode == "primary" and self._direct_healthy():
            records, fridge_source = self.direct.snapshot(), "decs-direct"
        elif primary_up:
            latest_doc, status_doc = primary
            records = dict(status_doc.get("records") or {})
            latest = latest_doc.get("readings")
            fridge_source = "proteox-dashboard"
            if status_doc.get("stale"):
                fridge_source = "proteox-dashboard (decs cache stale)"
        if self.direct.running():
            direct = self.direct.snapshot()
            if not records:
                records, fridge_source = direct, "decs-direct"
            else:  # own reads win conflicts; failed own reads only fill gaps
                for uri, item in direct.items():
                    if isinstance(item, dict) and not item.get("error") and item.get("record") is not None:
                        records[uri] = item
                    else:
                        records.setdefault(uri, item)
        self._overlay_fresh(records, now)
        water = self.water.read()
        snap = R.build_snapshot(records, latest, water, fridge_source=fridge_source,
                                stale_ms=cfg["live"]["staleSeconds"] * 1000, now=now)
        snap["source"]["water"] = (water or {}).get("via") or ("proteox-dashboard" if snap.get("water") else "none")
        snap["extra"] = CAT.extra_snapshot(records, cfg["views"], now, cfg["live"]["staleSeconds"] * 1000)
        snap["system"] = {"name": cfg["system"]["name"], "model": cfg["system"].get("model", "")}
        snap["hidden"] = list(cfg["views"].get("hidden", []))
        self._last_records, self._last_readings = records, {r.get("sensor"): r for r in (latest or []) if isinstance(r, dict)}
        snap["display"] = cfg["display"]
        LIM.annotate(snap, cfg["limits"])
        if self.config.state_model:
            try:
                snap["stateLogic"] = self.state_logic.evaluate(self.config.state_model, cfg["states"], snap)
            except Exception:   # a guide must never cost the readings
                log.exception("state logic failed")
        snap["logging"] = {"intervalSeconds": cfg["logging"]["intervalSeconds"], "lastLoggedAt": self._last_log_ms or None}
        try:
            self.control.tick()
            snap["operate"] = self.control.status()      # this gateway's own control ("control" is DECS's session info)
            snap["readOnly"] = not snap["operate"]["enabled"]
        except Exception:
            log.exception("control status failed")

        # discrete state changes (every refresh)
        if fridge_source != "none":
            states = R.discrete_state(snap)
            if self._last_states is not None:
                changes = [(k, self._last_states.get(k), v) for k, v in states.items() if self._last_states.get(k) != v]
                if changes:
                    self.store.add_state_changes(now, changes, fridge_source)
            self._last_states = states

        # numeric logging on the configured interval, aligned to wall-clock boundaries
        interval_ms = cfg["logging"]["intervalSeconds"] * 1000
        if fridge_source != "none" and now // interval_ms != self._last_log_ms // interval_ms:
            self.store.add_readings(now, R.numeric_rows(snap), fridge_source)
            self._last_log_ms = now
            snap["logging"]["lastLoggedAt"] = now

        if now - self._last_history_check > 60000:
            self._last_history_check = now
            h = self.health.source("history-api")
            try:
                _, ms = self.dashboard.history_health()
                self._transition("history-api", h.ok(ms), "up")
            except (UpstreamError, ValueError) as exc:
                self._transition("history-api", h.fail(exc), h.state, str(exc))

        if now - self._last_prune_ms > 3600000:
            self._last_prune_ms = now
            self.store.prune(now - cfg["logging"]["retentionDays"] * 86400000)

        with self._lock:
            self._snapshot = snap
        return snap

    # ---- queries -------------------------------------------------------------------------
    def endpoint_table(self):
        """Every endpoint name in use, its default, and what it currently returns (for Settings)."""
        over = self.config.section("endpoints")
        out = []
        for key, e in mapping.ENDPOINTS.items():
            d = mapping.DEFAULT_ENDPOINTS[key]
            row = {"id": key, "kind": e["kind"], "label": e["label"], "uri": e.get("uri"), "visa": e.get("visa"),
                   "defaultUri": d.get("uri"), "defaultVisa": d.get("visa"), "edited": key in over}
            item = self._last_records.get(e.get("uri")) if e.get("uri") else None
            reading = self._last_readings.get(e.get("visa")) if e.get("visa") else None
            own = isinstance(item, dict) and item.get("via") == "decs-direct" and item.get("record") is not None and not item.get("error")
            if reading is not None and not own:   # same precedence as the snapshot: own DECS read wins
                row.update(value=reading.get("value"), display=str(reading.get("value")), via="dashboard (sensor id)", ok=True)
            elif isinstance(item, dict) and item.get("record") is not None and not item.get("error"):
                v, disp, unit, _ = CAT.decode(e["uri"], item["record"])
                row.update(value=v, display=disp, via="own DECS session" if own else (item.get("via") or "decs"), ok=True)
                if own and reading is not None and isinstance(v, (int, float)) and isinstance(reading.get("value"), (int, float)):
                    rv = reading["value"]
                    if abs(v - rv) > max(1e-9, 0.05 * max(abs(v), abs(rv))):
                        row["conflict"] = "dashboard says %s" % rv
            else:
                row.update(value=None, display="—", ok=False,
                           via=(item or {}).get("error") or ("not read yet" if e.get("uri") else "no data"))
            out.append(row)
        return out

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def history(self, channel, start_ms, end_ms, source="auto"):
        from .mapping import CHANNELS
        meta = CHANNELS.get(channel)
        if not meta and channel.startswith("x:") and channel[2:] in CAT.READABLE:   # added DECS value: local log only
            unit = next((x.get("unit") for x in (self.snapshot() or {}).get("extra", []) if x["uri"] == channel[2:]), "")
            meta = {"unit": unit or "", "upstreamSensor": None}
        if not meta:
            raise ValueError("unknown channel")
        if not (0 <= start_ms < end_ms) or end_ms - start_ms > 31 * 86400000:
            raise ValueError("use start_ms < end_ms with at most a 31-day window")
        sensor = meta["upstreamSensor"]
        use_upstream = source == "upstream" or (
            source == "auto" and sensor and self.health.source("history-api").state != "down")
        if use_upstream and sensor:
            span = end_ms - start_ms
            # raw samples arrive every ~2 s; above 1 h use the 1-minute min/max/last summaries
            resolution = "raw" if span <= 3600000 else "1m"
            try:
                rows, truncated = self.dashboard.data(sensor, max(start_ms, end_ms - 30 * 86400000), end_ms, resolution)
                self.health.source("history-api").ok()
                if resolution == "raw":
                    pts = [[r["timestamp_ms"], r.get("value"), None, None] for r in rows]
                else:
                    pts = [[r["timestamp_ms"], r.get("last"), r.get("minimum"), r.get("maximum")] for r in rows]
                return {"channel": channel, "unit": meta["unit"], "source": "history-api", "resolution": resolution,
                        "upstreamSensor": sensor, "columns": ["t", "value", "min", "max"], "points": pts,
                        "truncated": truncated}
            except (UpstreamError, ValueError) as exc:
                self.health.source("history-api").fail(exc)
                if source == "upstream":
                    raise
        rows = self.store.readings(channel, start_ms, end_ms)
        return {"channel": channel, "unit": meta["unit"], "source": "local", "resolution":
                "%ss samples" % self.config.section("logging")["intervalSeconds"],
                "columns": ["t", "value", "min", "max"], "points": [[t, v, None, None] for t, v, _ in rows],
                "truncated": len(rows) >= 20000}
