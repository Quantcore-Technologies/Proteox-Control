"""Settings login: who may change THIS gateway's own settings from the dashboard.

It never unlocks anything on the fridge (there is nothing to unlock: the gateway has no write path to it).
The setup program writes the login with ``tools/configure.py --set-user``. Only a salted scrypt hash is
stored (.private/users.json). Sessions live in memory: restarting the gateway signs everyone out.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

IDLE_S = 30 * 60            # signed out after 30 min without a settings request
MAX_S = 12 * 3600           # and in any case after 12 h
MAX_SESSIONS = 50
MAX_FAILS, FAIL_WINDOW_S = 5, 300   # per address: 5 wrong passwords in 5 min, then wait
MIN_PASSWORD = 8
_USER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$")
_N, _R, _P = 2 ** 14, 8, 1


class LoginError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _hash(password, salt, n=_N, r=_R, p=_P):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def set_user(path, user, password):
    """Create or replace the settings login (one user; the file holds no password, only its hash)."""
    user = (user or "").strip()
    if not _USER.match(user):
        raise ValueError("user name: 1-64 letters, digits, _ . @ -")
    if len(password or "") < MIN_PASSWORD:
        raise ValueError("password: at least %d characters" % MIN_PASSWORD)
    if len(password) > 256:
        raise ValueError("password: at most 256 characters")
    salt = secrets.token_bytes(16)
    doc = {"users": {user: {"scheme": "scrypt", "n": _N, "r": _R, "p": _P, "salt": _b64(salt), "hash": _b64(_hash(password, salt))}}}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def read_users(path):
    try:
        users = json.loads(Path(path).read_text(encoding="utf-8-sig")).get("users")
        return users if isinstance(users, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


class Auth:
    def __init__(self, path, clock=time.monotonic):
        self.path, self._clock = Path(path), clock
        self._lock = threading.Lock()
        self._sessions = {}   # sha256(token) -> [user, created, last used]
        self._fails = {}      # address -> [times]

    def configured(self):
        return bool(read_users(self.path))

    def login(self, user, password, address):
        now = self._clock()
        with self._lock:
            recent = [t for t in self._fails.get(address, []) if now - t < FAIL_WINDOW_S]
            if len(recent) >= MAX_FAILS:
                raise LoginError(429, "Too many wrong passwords. Try again in %d min." % max(1, round((FAIL_WINDOW_S - (now - recent[0])) / 60)))
            # counted before the check, so parallel guesses cannot slip past the limit; cleared on success
            self._fails = {a: t for a, t in self._fails.items() if now - t[-1] < FAIL_WINDOW_S}
            self._fails[address] = recent + [now]
        users = read_users(self.path)
        if not users:
            raise LoginError(403, "No settings login is set on this gateway. Set one with the setup program.")
        ok = False
        if isinstance(user, str) and isinstance(password, str) and len(password) <= 256:
            rec = users.get(user.strip())
            try:   # an unknown user costs the same time as a wrong password
                salt = base64.b64decode(rec["salt"]) if rec else b"\0" * 16
                got = _hash(password, salt, *((rec["n"], rec["r"], rec["p"]) if rec else ()))
                ok = bool(rec) and hmac.compare_digest(got, base64.b64decode(rec["hash"]))
            except (KeyError, TypeError, ValueError):
                ok = False
        if not ok:
            raise LoginError(401, "Wrong user name or password.")
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._fails.pop(address, None)
            self._purge(now)
            while len(self._sessions) >= MAX_SESSIONS:
                self._sessions.pop(min(self._sessions, key=lambda k: self._sessions[k][2]))
            self._sessions[self._key(token)] = [user.strip(), now, now]
        return token, user.strip()

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()

    def _purge(self, now):
        self._sessions = {k: s for k, s in self._sessions.items() if now - s[2] < IDLE_S and now - s[1] < MAX_S}

    def user(self, header):
        """User name for an ``Authorization: Bearer <token>`` header, or None."""
        if not header or not header.startswith("Bearer "):
            return None
        now, key = self._clock(), self._key(header[7:].strip())
        with self._lock:
            self._purge(now)
            s = self._sessions.get(key)
            if not s:
                return None
            s[2] = now
            return s[0]

    def logout(self, header):
        if header and header.startswith("Bearer "):
            with self._lock:
                self._sessions.pop(self._key(header[7:].strip()), None)
