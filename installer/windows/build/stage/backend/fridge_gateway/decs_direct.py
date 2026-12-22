"""Own read-only connection to the oi.DECS WAMP router.

Used as the primary fridge source on a PC that reaches the router directly, or as a
failover/supplement on SD2.

Safety model (mirrors the existing observer bridge, mirror/readonly_visa_bridge.py):
  * authenticates with WAMP-CRA, then only *calls getter procedures* from a fixed allowlist
    (mapping.readable_uris()). No arguments are ever passed.
  * never calls claim/relinquish control, never publishes, never calls set_* procedures.
  * does NOT use the existing local VISA socket (127.0.0.1:33576). That socket accepts one
    client at a time and is owned by the running collector; connecting would block it.

Per the Proteox manual (5.3.3) any number of users may be logged in at once in remote mode;
in local mode DECS logs every other session out, which this service reports as "Local".

Requires the optional ``autobahn`` package. Credentials are read from a KEY=VALUE file and
never logged or returned by the API.
"""
import asyncio
import logging
import re
import socket
import threading
from pathlib import Path
from urllib.parse import urlsplit

from . import mapping
from .catalog import READABLE
from .decs_records import now_ms

log = logging.getLogger("fridge_gateway.decs_direct")
ALLOWED = mapping.readable_uris()
_FORBIDDEN = re.compile(r"(^|\.)(set_|claim|relinquish|publish|eventlog|reset|start|stop)", re.I)


def assert_readable(uri):
    # Built-in allowlist, or a getter/hybrid from the manual's API tables (setters are not in it).
    if (uri not in mapping.readable_uris() and uri not in READABLE) or _FORBIDDEN.search(uri):
        raise PermissionError("DECS URI not on the read-only allowlist: %s" % uri)
    return uri


def read_credentials(path):
    values = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    user, secret = values.get("WAMP_USER"), values.get("WAMP_USER_SECRET")
    if not user or not secret:
        raise RuntimeError("WAMP_USER / WAMP_USER_SECRET missing from credentials file")
    return user, secret


def available():
    try:
        import autobahn  # noqa: F401
        return True
    except ImportError:
        return False


def tcp_check(router_url, timeout=3.0):
    """Plain TCP reachability of the router (no WAMP traffic)."""
    parts = urlsplit(router_url)
    if parts.scheme not in ("ws", "wss") or not parts.hostname:
        raise ValueError("router URL must be ws://host:port/path")
    port = parts.port or (443 if parts.scheme == "wss" else 80)
    with socket.create_connection((parts.hostname, port), timeout=timeout):
        return parts.hostname, port


def _session_class(user, secret, on_join):
    """Build a WAMP session class whose only behaviour after login is ``on_join(session)``."""
    from autobahn.asyncio.wamp import ApplicationSession
    from autobahn.wamp import auth

    class ReadOnlySession(ApplicationSession):
        def onConnect(self):
            self.join(self.config.realm, ["wampcra"], user)

        def onChallenge(self, challenge):
            if challenge.method != "wampcra":
                raise RuntimeError("unsupported authentication method")
            key = secret
            if "salt" in challenge.extra:
                key = auth.derive_key(secret, challenge.extra["salt"], challenge.extra["iterations"],
                                      challenge.extra["keylen"])
            return auth.compute_wcs(key, challenge.extra["challenge"])

        async def onJoin(self, details):
            try:
                await on_join(self)
            finally:
                try:
                    self.leave()
                except Exception:  # transport already gone
                    asyncio.get_event_loop().stop()

        def onLeave(self, details):
            self.disconnect()

        def onDisconnect(self):
            try:
                asyncio.get_event_loop().stop()
            except RuntimeError:
                pass

        async def read(self, uri, timeout):
            """The only call path: an allowlisted getter with no arguments."""
            from autobahn.wamp.types import CallResult
            assert_readable(uri)
            result = await asyncio.wait_for(self.call(assert_readable(uri)), timeout)
            return list(result.results) if isinstance(result, CallResult) else [result]

    return ReadOnlySession


def _run_session(router_url, realm, session_cls, connect_timeout=15, on_loop=None):
    """Run one WAMP session to completion on a fresh event loop in the current thread."""
    from autobahn.asyncio.wamp import ApplicationRunner
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    if on_loop:
        on_loop(loop)
    try:
        runner = ApplicationRunner(router_url, realm)
        loop.run_until_complete(asyncio.wait_for(runner.run(session_cls, start_loop=False), connect_timeout))
        loop.run_forever()
    finally:
        try:  # let the WebSocket close handshake and transport callbacks finish before closing
            loop.run_until_complete(asyncio.sleep(0.3))
            pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        finally:
            if on_loop:
                on_loop(None)
            loop.close()


def check_router(router_url, realm, credentials_file, timeout=15):
    """Settings-dialog check: TCP, WAMP login, one read of the control mode. Returns a dict."""
    out = {"target": router_url, "tcp": False, "login": False, "read": False}
    try:
        out["host"], out["port"] = tcp_check(router_url)
        out["tcp"] = True
    except (OSError, ValueError) as exc:
        out["error"] = "TCP: %s" % exc
        return out
    if not available():
        out["error"] = "autobahn not installed"
        return out
    try:
        user, secret = read_credentials(credentials_file)
    except Exception as exc:
        out["error"] = "credentials unavailable: %s" % type(exc).__name__
        return out

    async def on_join(session):
        out["login"] = True
        fields = await session.read(mapping.SESSION_URIS["control_mode"], 5)
        out["read"] = True
        out["controlMode"] = "Remote" if fields and fields[0] == 1 else "Local"

    result = {}

    def worker():
        try:
            _run_session(router_url, realm, _session_class(user, secret, on_join), timeout)
        except Exception as exc:
            result["error"] = type(exc).__name__
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    t.join(timeout + 10)
    if not out["read"]:
        out["error"] = result.get("error") or ("login failed or timed out" if not out["login"] else "read failed")
    return out


class DecsDirect:
    """Background thread holding one WAMP session that polls allowlisted getters."""

    def __init__(self, cfg, health):
        self.cfg = cfg
        self.health = health.source("decs-direct", cfg["routerUrl"])
        self.records = {}
        self.cycles = 0
        self.last_cycle = None
        self._absent = {}
        self._lock = threading.Lock()
        self._thread = None
        self._loop = None
        self._stop = threading.Event()
        self.state = "stopped"
        self.error = None

    available = staticmethod(available)

    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def snapshot(self):
        with self._lock:
            return dict(self.records)

    def start(self):
        if self.running():
            return
        if not available():
            self.state, self.error = "unavailable", "autobahn not installed (pip install autobahn)"
            self.health.fail(self.error)
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="decs-direct", daemon=True)
        self._thread.start()

    def stop(self):
        """Ask the poll loop to finish; it then leaves the WAMP session cleanly."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
            loop = self._loop
            if self._thread.is_alive() and loop and loop.is_running():  # stuck: force the loop down
                loop.call_soon_threadsafe(loop.stop)
                self._thread.join(timeout=5)
        self._thread = None
        self.state = "stopped"

    async def _poll(self, session):
        self.state = "connected"
        self.error = None
        poll = max(2, int(self.cfg.get("pollSeconds", 5)))
        timeout = max(1, int(self.cfg.get("callTimeoutSeconds", 4)))
        dead = 0
        while not self._stop.is_set():
            started, ok, lost = now_ms(), 0, False
            extra = set(self.cfg.get("extraUris") or ())  # user-selected view data
            if self.cfg.get("scope") == "supplement":
                # Dashboard is healthy: read only what it does not provide (compressor, UPS, session, extras).
                uris = sorted(set(self.cfg.get("supplementUris") or ()) | extra)
            else:
                uris = sorted(mapping.readable_uris() | extra)
            for uri in uris:
                if now_ms() - self._absent.get(uri, -10**12) < 600000:
                    continue  # not provided by this system (e.g. other compressor model); retry every 10 min
                try:
                    # Same shape the existing bridge stores: always a list of fields.
                    item = {"record": await session.read(uri, timeout), "receivedAt": now_ms(), "via": "decs-direct"}
                    ok += 1
                except PermissionError:
                    raise
                except Exception as exc:
                    code = getattr(exc, "error", None) or type(exc).__name__
                    if code in ("wamp.error.invalid_uri", "wamp.error.no_such_procedure"):
                        self._absent[uri] = now_ms()
                    item = {"record": None, "error": code, "receivedAt": now_ms()}
                    lost = lost or code == "TransportLost"
                with self._lock:
                    self.records[uri] = item
                if lost:
                    break
            self.cycles += 1
            self.last_cycle = {"at": now_ms(), "ok": ok, "total": len(uris), "ms": now_ms() - started}
            if ok:
                self.health.ok(now_ms() - started)
            else:
                self.health.fail("all DECS reads failed")
            # A dropped connection never comes back by itself (every call fails at once with TransportLost):
            # leave the session so _run logs in again.
            dead = 0 if ok else dead + 1
            if lost or dead >= 3:
                self.state, self.error = "reconnecting", "connection lost" if lost else "reads failing"
                return
            for _ in range(poll * 10):
                if self._stop.is_set():
                    break
                await asyncio.sleep(0.1)

    def _run(self):
        try:
            user, secret = read_credentials(self.cfg["credentialsFile"])
        except Exception as exc:  # never include file contents
            self.state, self.error = "error", "credentials unavailable: %s" % type(exc).__name__
            self.health.fail(self.error)
            return
        session_cls = _session_class(user, secret, self._poll)
        while not self._stop.is_set():
            self.state = "connecting"
            try:
                _run_session(self.cfg["routerUrl"], self.cfg["realm"], session_cls, 15,
                             on_loop=lambda loop: setattr(self, "_loop", loop))
                if self.state == "connecting":  # router closed us before join (e.g. Local mode)
                    self.state, self.error = "rejected", "session closed before login completed"
                    self.health.fail(self.error)
                elif self.state == "reconnecting":   # the poll loop dropped a dead connection: log in again soon
                    log.warning("own DECS session %s; logging in again", self.error)
                    self._stop.wait(3)
                    continue
                else:
                    self.state = "disconnected"
            except Exception as exc:
                self.state, self.error = "error", type(exc).__name__
                self.health.fail("connect failed: %s" % type(exc).__name__)
            self._stop.wait(15)  # reconnect back-off
