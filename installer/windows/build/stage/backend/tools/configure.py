"""Edit config/gateway.json from the installers (Windows setup wizard, Linux setup TUI) or by hand.

    python tools/configure.py --config config/gateway.json --init
    python tools/configure.py --config config/gateway.json --set server.host=127.0.0.1 --set decsDirect.mode=primary
    python tools/configure.py --config config/gateway.json --show
    python tools/configure.py --check-creds .private/decsvisa.env
    python tools/configure.py --config config/gateway.json --set-user NAME      (asks for the password)

--set takes section.key=value; the value is read as JSON when it parses (8097, true, ["pi"]) and as a
string otherwise. The result is validated by loading it the way the gateway does; on any error the file
is left unchanged and the exit code is 2. Credential values are never printed, only which keys exist.
--set-user sets the login for changing this gateway's settings from the dashboard; only a hash is stored.
"""
import argparse
import getpass
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fridge_gateway import auth  # noqa: E402
from fridge_gateway.config import Config  # noqa: E402

CRED_KEYS = ("WAMP_USER", "WAMP_USER_SECRET")


def cred_keys(path):
    """Names of the credential keys present (non-empty) in a KEY=VALUE file."""
    found = []
    try:
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in CRED_KEYS and v.strip():
                found.append(k.strip())
    except OSError:
        return None
    return found


def parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def apply_set(data, item):
    if "=" not in item or "." not in item.split("=", 1)[0]:
        raise ValueError("--set expects section.key=value, got %r" % item)
    path, value = item.split("=", 1)
    keys = path.split(".")
    node = data
    for k in keys[:-1]:
        node = node.setdefault(k, {})
        if not isinstance(node, dict):
            raise ValueError("%s is not a section" % k)
    node[keys[-1]] = parse_value(value)


def summary(cfg_path):
    cfg = Config(str(cfg_path))
    d = cfg.get()
    creds = cfg.resolve(d["decsDirect"]["credentialsFile"]).resolve()
    keys = cred_keys(creds)
    return {
        "config": str(cfg_path),
        "system": d["system"].get("name"),
        "server": {"host": d["server"]["host"], "port": d["server"]["port"], "staticDir": d["server"].get("staticDir")},
        "decsDirect": {"mode": d["decsDirect"]["mode"], "routerUrl": d["decsDirect"]["routerUrl"],
                       "credentialsFile": str(creds), "credentialKeys": keys if keys is not None else "missing"},
        "fridge": {"dashboardUrl": d["fridge"]["dashboardUrl"], "historyApiUrl": d["fridge"]["historyApiUrl"]},
        "settingsLogin": sorted(auth.read_users(cfg.resolve(d["server"]["usersFile"]))) or "not set",
        "logging": {"database": str(cfg.resolve(d["logging"]["database"]).resolve())},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default=str(ROOT / "config" / "gateway.json"))
    ap.add_argument("--init", action="store_true", help="create the config from gateway.example.json if missing")
    ap.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE")
    ap.add_argument("--show", action="store_true", help="print the effective settings (no secrets)")
    ap.add_argument("--check-creds", metavar="FILE", help="report which credential keys a file holds")
    ap.add_argument("--set-user", metavar="NAME", help="set the settings login (replaces the current one)")
    ap.add_argument("--password-stdin", action="store_true", help="with --set-user: read the password from standard input")
    ap.add_argument("--remove-user", action="store_true", help="remove the settings login (settings become view-only)")
    a = ap.parse_args(argv)

    if a.check_creds:
        keys = cred_keys(a.check_creds)
        if keys is None:
            print("cannot read %s" % a.check_creds)
            return 2
        missing = [k for k in CRED_KEYS if k not in keys]
        print("keys present: %s%s" % (", ".join(keys) or "none", ("; missing: " + ", ".join(missing)) if missing else ""))
        return 0 if not missing else 1

    cfg_path = Path(a.config)
    if a.init and not cfg_path.exists():
        example = cfg_path.parent / "gateway.example.json"
        shutil.copyfile(example, cfg_path)
        print("created %s from %s" % (cfg_path, example.name))

    if a.set:
        original = cfg_path.read_text(encoding="utf-8-sig") if cfg_path.exists() else "{}"
        data = json.loads(original)
        try:
            for item in a.set:
                apply_set(data, item)
            tmp = cfg_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            Config(str(tmp))           # validates exactly as the gateway will (relative paths: same folder)
            os.replace(tmp, cfg_path)
        except (ValueError, KeyError, TypeError) as exc:
            try:
                tmp.unlink()
            except (OSError, NameError):
                pass
            print("not saved: %s" % exc)
            return 2
        print("saved %s" % cfg_path)

    if a.set_user or a.remove_user:
        cfg = Config(str(cfg_path))
        users = cfg.resolve(cfg.section("server")["usersFile"]).resolve()
        if a.remove_user:
            users.unlink(missing_ok=True)
            print("settings login removed")
        else:
            if a.password_stdin:
                password = sys.stdin.buffer.readline().decode("utf-8-sig").rstrip("\r\n")
            else:
                password = getpass.getpass("Password for %s: " % a.set_user)
                if getpass.getpass("Again: ") != password:
                    print("not saved: the passwords differ")
                    return 2
            try:
                auth.set_user(users, a.set_user, password)
            except ValueError as exc:
                print("not saved: %s" % exc)
                return 2
            print("settings login saved for %s" % a.set_user.strip())

    if a.show or not (a.set or a.init or a.set_user or a.remove_user):
        print(json.dumps(summary(cfg_path), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
