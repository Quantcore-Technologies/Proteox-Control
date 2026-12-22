"""Local SQLite store (the deployment's own database file)."""
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts_ms INTEGER NOT NULL,
    channel TEXT NOT NULL,
    value REAL,
    valid INTEGER,
    source_ts_ms INTEGER,
    source TEXT,
    PRIMARY KEY (ts_ms, channel)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS readings_channel_ts ON readings(channel, ts_ms);
CREATE TABLE IF NOT EXISTS state_changes (
    ts_ms INTEGER NOT NULL,
    channel TEXT NOT NULL,
    before TEXT,
    after TEXT,
    source TEXT,
    PRIMARY KEY (ts_ms, channel)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS health_events (
    ts_ms INTEGER NOT NULL,
    source TEXT NOT NULL,
    before TEXT,
    after TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS control_log (
    ts_ms INTEGER NOT NULL,
    user TEXT,
    device TEXT,
    action TEXT,
    value TEXT,
    ok INTEGER,
    detail TEXT
);
"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    def add_readings(self, ts_ms, rows, source):
        data = [(ts_ms, ch, v if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
                 None if valid is None else int(bool(valid)), sts, source) for ch, v, valid, sts in rows]
        with self._lock:
            self._db.executemany("INSERT OR REPLACE INTO readings VALUES (?,?,?,?,?,?)", data)
            self._db.commit()
        return len(data)

    def add_state_changes(self, ts_ms, changes, source):
        with self._lock:
            self._db.executemany("INSERT OR REPLACE INTO state_changes VALUES (?,?,?,?,?)",
                                 [(ts_ms, ch, b, a, source) for ch, b, a in changes])
            self._db.commit()

    def add_health_event(self, ts_ms, source, before, after, detail):
        with self._lock:
            self._db.execute("INSERT INTO health_events VALUES (?,?,?,?,?)", (ts_ms, source, before, after, detail))
            self._db.commit()

    def add_control(self, ts_ms, user, device, action, value, ok, detail):
        """Every command sent to the fridge (or refused) and every claim / release. Never pruned."""
        with self._lock:
            self._db.execute("INSERT INTO control_log VALUES (?,?,?,?,?,?,?)",
                             (ts_ms, user, device, action, value, int(bool(ok)), detail))
            self._db.commit()

    def control_log(self, limit=200):
        with self._lock:
            cur = self._db.execute("SELECT ts_ms, user, device, action, value, ok, detail FROM control_log "
                                   "ORDER BY ts_ms DESC LIMIT ?", (limit,))
            return cur.fetchall()

    def readings(self, channel, start_ms, end_ms, limit=20000):
        with self._lock:
            cur = self._db.execute(
                "SELECT ts_ms, value, valid FROM readings WHERE channel=? AND ts_ms>=? AND ts_ms<? "
                "ORDER BY ts_ms LIMIT ?", (channel, start_ms, end_ms, limit))
            return cur.fetchall()

    def state_changes(self, start_ms, end_ms, limit=500):
        with self._lock:
            cur = self._db.execute(
                "SELECT ts_ms, channel, before, after, source FROM state_changes WHERE ts_ms>=? AND ts_ms<? "
                "ORDER BY ts_ms DESC LIMIT ?", (start_ms, end_ms, limit))
            return cur.fetchall()

    def health_events(self, limit=100):
        with self._lock:
            cur = self._db.execute("SELECT ts_ms, source, before, after, detail FROM health_events "
                                   "ORDER BY ts_ms DESC LIMIT ?", (limit,))
            return cur.fetchall()

    def stats(self):
        with self._lock:
            n, first, last = self._db.execute("SELECT COUNT(*), MIN(ts_ms), MAX(ts_ms) FROM readings").fetchone()
        return {"readings": n, "firstMs": first, "lastMs": last, "file": str(self.path)}

    def prune(self, before_ms):
        with self._lock:
            self._db.execute("DELETE FROM readings WHERE ts_ms<?", (before_ms,))
            self._db.execute("DELETE FROM state_changes WHERE ts_ms<?", (before_ms,))
            self._db.execute("DELETE FROM health_events WHERE ts_ms<?", (before_ms,))
            self._db.commit()
