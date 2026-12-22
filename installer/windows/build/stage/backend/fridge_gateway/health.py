"""Per-source health tracking (API health shown in the UI and logged on transitions)."""
import threading

from .decs_records import now_ms


class SourceHealth:
    def __init__(self, name, url=None, failures_before_down=3):
        self.name = name
        self.url = url
        self.threshold = failures_before_down
        self.state = "unknown"
        self.last_ok = None
        self.last_attempt = None
        self.last_error = None
        self.last_error_at = None
        self.consecutive_failures = 0
        self.consecutive_ok = 0
        self.latency_ms = None
        self.checks = 0
        self.successes = 0
        self.since = now_ms()

    def ok(self, latency_ms=None):
        prev = self.state
        self.checks += 1
        self.successes += 1
        self.consecutive_failures = 0
        self.consecutive_ok += 1
        self.last_attempt = self.last_ok = now_ms()
        self.latency_ms = latency_ms
        self.state = "up"
        if prev != "up":
            self.since = self.last_ok
        return prev

    def fail(self, error):
        prev = self.state
        self.checks += 1
        self.consecutive_ok = 0
        self.consecutive_failures += 1
        self.last_attempt = self.last_error_at = now_ms()
        self.last_error = str(error)[:300]
        new = "down" if self.consecutive_failures >= self.threshold else "degraded"
        if new != prev:
            self.since = self.last_attempt
        self.state = new
        return prev

    def as_dict(self):
        return {"name": self.name, "url": self.url, "state": self.state, "since": self.since,
                "lastOk": self.last_ok, "lastAttempt": self.last_attempt, "lastError": self.last_error,
                "lastErrorAt": self.last_error_at, "consecutiveFailures": self.consecutive_failures,
                "latencyMs": self.latency_ms, "checks": self.checks, "successes": self.successes}


class HealthBoard:
    def __init__(self, failures_before_down=3):
        self._lock = threading.Lock()
        self._sources = {}
        self.threshold = failures_before_down

    def source(self, name, url=None):
        with self._lock:
            s = self._sources.get(name)
            if s is None:
                s = self._sources[name] = SourceHealth(name, url, self.threshold)
            elif url:
                s.url = url
            return s

    def as_dict(self):
        with self._lock:
            return {k: v.as_dict() for k, v in self._sources.items()}
