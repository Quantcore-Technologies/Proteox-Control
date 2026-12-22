#!/usr/bin/env python3
"""Text-menu setup for the read-only fridge gateway on Linux / Raspberry Pi OS (started by setup.sh).

Gateway   Python environment, settings, DECS login, test, systemd service, nginx on port 80, ufw.
Viewer    maps proteox.quantcore.co.uk to a gateway in /etc/hosts, optional Pi full-screen kiosk.
Status / Logs / Restart / Remove.

Uses whiptail (installed on Debian, Ubuntu and Raspberry Pi OS) or dialog, else plain prompts.
--dry-run prints every command and file write instead of doing it (for trying it out).
"""
import argparse
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]            # backend/
REPO = ROOT.parent
UNIT = Path("/etc/systemd/system/fridge-gateway.service")
NGINX_SITE = Path("/etc/nginx/sites-available/fridge-gateway")
NGINX_LINK = Path("/etc/nginx/sites-enabled/fridge-gateway")
HOSTS = Path("/etc/hosts")
DEFAULT_HOST = "proteox.quantcore.co.uk"
LOCAL_IP = "127.80.0.1"   # the gateway machine resolves the name to this loopback alias, not 127.0.0.1
DEFAULT_RANGES = "130.209.0.0/16 172.20.0.0/16 172.30.0.0/16"
TITLE = "Proteox fridge gateway (read-only)"
DRY = False


# ---------------------------------------------------------------------------------------------- UI
class Plain:
    def msg(self, text, title=TITLE):
        print("\n== %s ==\n%s\n" % (title, text))
        input("[Enter] ")

    def yesno(self, text, default=True, title=TITLE):
        a = input("\n%s\n%s [%s] " % (title, text, "Y/n" if default else "y/N")).strip().lower()
        return default if not a else a.startswith("y")

    def input(self, text, value="", title=TITLE, password=False):
        a = input("\n%s\n%s [%s] " % (title, text, "hidden" if password and value else value)).strip()
        return a or value

    def menu(self, text, items, default=None, title=TITLE):
        print("\n== %s ==\n%s" % (title, text))
        for k, label in items:
            print("  %-10s %s" % (k, label))
        a = input("choice [%s] " % (default or items[0][0])).strip()
        return a or default or items[0][0]

    def text(self, body, title=TITLE):
        print("\n== %s ==\n%s" % (title, body))
        input("[Enter] ")

    def info(self, text):
        print(".. " + text)


class Whip(Plain):
    def __init__(self, exe):
        self.exe = exe

    def _run(self, args):
        p = subprocess.run([self.exe, "--title", TITLE] + args, stderr=subprocess.PIPE)
        return p.returncode, p.stderr.decode(errors="replace").strip()

    def msg(self, text, title=TITLE):
        self._run(["--msgbox", text, "20", "76"])

    def yesno(self, text, default=True, title=TITLE):
        rc, _ = self._run(["--yesno", text, "20", "76"] + ([] if default else ["--defaultno"]))
        return rc == 0

    def input(self, text, value="", title=TITLE, password=False):
        rc, out = self._run(["--passwordbox" if password else "--inputbox", text, "12", "76", value])
        if rc != 0:
            raise KeyboardInterrupt
        return out or value

    def menu(self, text, items, default=None, title=TITLE):
        args = ["--menu", text, "22", "78", str(min(len(items), 12))]
        if default:
            args = ["--default-item", default] + args
        for k, label in items:
            args += [k, label]
        rc, out = self._run(args)
        if rc != 0:
            raise KeyboardInterrupt
        return out

    def text(self, body, title=TITLE):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt") as f:
            f.write(body)
        self._run(["--scrolltext", "--textbox", f.name, "24", "90"])
        os.unlink(f.name)

    def info(self, text):
        subprocess.run([self.exe, "--title", TITLE, "--infobox", text, "8", "76"])


def make_ui(plain):
    if not plain and sys.stdin.isatty():
        for exe in ("whiptail", "dialog"):
            if shutil.which(exe):
                return Whip(exe)
    return Plain()


# ----------------------------------------------------------------------------------------- helpers
def run(cmd, check=True, capture=False, user=None, timeout=None, stdin=None):
    """Run a command (list). In --dry-run only print it."""
    if user and user != "root":
        cmd = ["sudo", "-u", user, "-H"] + cmd
    if DRY:
        print("[dry-run] $ " + " ".join(str(c) for c in cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    p = subprocess.run([str(c) for c in cmd], text=True, timeout=timeout, input=stdin,
                       stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
    if check and p.returncode != 0:
        raise RuntimeError("%s failed (exit %s)%s" % (" ".join(map(str, cmd[:4])), p.returncode,
                                                      ("\n" + (p.stderr or "")[-800:]) if capture else ""))
    return p


def write(path, text, mode=None, owner=None):
    path = Path(path)
    if DRY:
        print("[dry-run] write %s (%d bytes)%s" % (path, len(text), " mode %o" % mode if mode else ""))
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode is not None:
        os.chmod(path, mode)
    if owner:
        shutil.chown(path, owner, owner)


def chown_tree(path, owner):
    if DRY or not Path(path).exists():
        return
    run(["chown", "-R", "%s:%s" % (owner, owner), str(path)])


def http_status(url, timeout=4):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def is_gateway(base):
    """True when base (http://host[:port]) answers /healthz like the fridge gateway (not just any web server)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "/healthz", timeout=4) as r:
            body = r.read(2000)
    except urllib.error.HTTPError as e:
        body = e.read(2000) if e.code == 503 else b""
    except Exception:
        return False
    return b'"service"' in body


def local_ips():
    p = subprocess.run(["hostname", "-I"], text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) \
        if shutil.which("hostname") else None
    return [ip for ip in (p.stdout.split() if p and p.returncode == 0 else []) if "." in ip and not ip.startswith("169.254.")]


def venv_python():
    return ROOT / ".venv" / "bin" / "python"


def gateway_python():
    """The interpreter the service uses: backend/.venv (made here), else conda env, else python3."""
    if venv_python().exists() or DRY:
        return venv_python()
    if shutil.which("conda"):
        p = subprocess.run(["conda", "env", "list"], text=True, stdout=subprocess.PIPE)
        for line in p.stdout.splitlines():
            if line.split()[:1] == ["fridge-gateway"]:
                return Path(line.split()[-1]) / "bin" / "python"
    return Path(shutil.which("python3") or "python3")


def cred_keys(path):
    try:
        keys = []
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() in ("WAMP_USER", "WAMP_USER_SECRET") and v.strip():
                    keys.append(k.strip())
        return keys
    except OSError:
        return None


def load_config():
    f = ROOT / "config" / "gateway.json"
    try:
        return json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def get(d, section, key, default):
    return (d.get(section) or {}).get(key, default)


def run_as_user():
    u = os.environ.get("SUDO_USER") or "root"
    try:
        pwd.getpwnam(u)
    except KeyError:
        u = "root"
    return u


# ----------------------------------------------------------------------------------------- gateway
def ensure_python(ui):
    if venv_python().exists():
        return
    ui.info("Creating the Python environment in backend/.venv (needs internet once)...")
    if run(["python3", "-c", "import venv, ensurepip"], check=False, capture=True).returncode != 0:
        run(["apt-get", "install", "-y", "python3-venv"])
    run(["python3", "-m", "venv", "--system-site-packages", str(ROOT / ".venv")])
    p = run([str(venv_python()), "-m", "pip", "install", "--quiet", "-r", str(ROOT / "requirements-optional.txt")],
            check=False, capture=True, timeout=600)
    if p.returncode != 0:
        ui.info("pip could not reach PyPI; trying the distribution's python3-autobahn package...")
        run(["apt-get", "install", "-y", "python3-autobahn"])


def setup_gateway(ui):
    cfg = load_config()
    runas = run_as_user()
    ui.msg("This sets up THIS machine as the gateway:\n\n"
           "  - Python environment (backend/.venv, autobahn)\n"
           "  - settings and the DECS login\n"
           "  - a one-refresh read-only test\n"
           "  - the systemd service fridge-gateway (starts at boot)\n"
           "  - optional nginx on port 80 and a ufw rule\n\n"
           "Folder: %s\nRuns as user: %s\n\nThe gateway only reads; it never changes the fridge." % (REPO, runas))

    mode = ui.menu("DECS mode: where the gateway reads from", [
        ("primary", "DECS directly; SD2 dashboard only as fallback (PC on the fridge LAN)"),
        ("failover", "SD2 dashboard; own DECS session only when it is down"),
        ("always", "SD2 dashboard, plus own DECS session to fill gaps"),
        ("off", "SD2 dashboard only, never DECS")], default=get(cfg, "decsDirect", "mode", "primary"))
    router = ui.input("DECS router", get(cfg, "decsDirect", "routerUrl", "ws://192.168.1.254:8080/ws"))
    dash = ui.input("SD2 Proteox Dashboard", get(cfg, "fridge", "dashboardUrl", "http://130.209.177.88:8088"))
    hist = ui.input("SD2 history API", get(cfg, "fridge", "historyApiUrl", "http://130.209.177.88:8090"))

    creds = ROOT / ".private" / "decsvisa.env"
    have = cred_keys(creds) or []
    if mode != "off":
        items = [("file", "Copy a decsvisa.env file"), ("type", "Type WAMP_USER and WAMP_USER_SECRET"), ("none", "No login (DECS off)")]
        if len(have) == 2:
            items.insert(0, ("keep", "Keep the installed login"))
        how = ui.menu("DECS login (the same as the existing Proteox Dashboard)", items, default=items[0][0])
        if how == "file":
            src = ui.input("Path to decsvisa.env (from SD2: Documents\\Proteox Dashboard\\.private\\)", "")
            keys = cred_keys(src) or []
            if len(keys) < 2:
                ui.msg("%s does not hold WAMP_USER and WAMP_USER_SECRET. Run the setup again when you have it." % src)
                return
            write(creds, Path(src).read_text(encoding="utf-8-sig"), 0o600, runas)
        elif how == "type":
            user = ui.input("WAMP_USER")
            secret = ui.input("WAMP_USER_SECRET", password=True)
            write(creds, "WAMP_USER=%s\nWAMP_USER_SECRET=%s\n" % (user.strip(), secret.strip()), 0o600, runas)
        elif how == "none":
            mode = "off"
    if not DRY:
        (ROOT / ".private").mkdir(exist_ok=True)
        os.chmod(ROOT / ".private", 0o700)

    users = ROOT / ".private" / "users.json"
    items = [("set", "Set a user name and password"), ("none", "No login: settings stay view-only")]
    if users.exists():
        items.insert(0, ("keep", "Keep the current login"))
    login = ui.menu("Settings login: lets someone change this gateway's settings (data sources, logging, panels, limits) "
                    "from the dashboard. It never gives control of the fridge.", items, default=items[0][0])
    login_user = login_pass = ""
    while login == "set":
        login_user = ui.input("Settings login: user name", login_user).strip()
        login_pass = ui.input("Settings login: password (at least 8 characters; not one used elsewhere, the dashboard is http)", password=True)
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$", login_user) or len(login_pass) < 8:
            ui.msg("User name: letters, digits and _ . @ - only. Password: at least 8 characters.")
        elif ui.input("Settings login: password again", password=True) != login_pass:
            ui.msg("The two passwords differ.")
        else:
            break

    use_nginx = ui.yesno("Serve the dashboard on port 80 with nginx?\n\n"
                         "Yes: http://%s/ (no port number). nginx forwards to the gateway, which then listens "
                         "on this machine only (127.0.0.1:8097). nginx is installed with apt if needed and "
                         "replaces nginx's default welcome page.\n\n"
                         "No: the gateway itself answers on port 8097 (http://%s:8097/)." % (DEFAULT_HOST, DEFAULT_HOST))
    host_name = ui.input("Dashboard name (for nginx and the viewers' hosts entries)", DEFAULT_HOST) if use_nginx else DEFAULT_HOST
    port = 8097
    open_fw = shutil.which("ufw") and ui.yesno("Allow TCP %d through ufw from campus and VPN?\n\n%s" % (80 if use_nginx else port, DEFAULT_RANGES))

    ensure_python(ui)
    py = gateway_python()
    ui.info("Writing settings...")
    sets = ["server.host=%s" % ("127.0.0.1" if use_nginx else "0.0.0.0"), "server.port=%d" % port,
            "server.staticDir=../../web", "decsDirect.mode=" + mode, "decsDirect.routerUrl=" + router,
            "decsDirect.credentialsFile=../.private/decsvisa.env", "fridge.dashboardUrl=" + dash.rstrip("/"),
            "fridge.historyApiUrl=" + hist.rstrip("/"), "logging.database=../data/fridge-gateway.sqlite3"]
    args = [str(py), str(ROOT / "tools" / "configure.py"), "--config", str(ROOT / "config" / "gateway.json"), "--init"]
    for s in sets:
        args += ["--set", s]
    p = run(args, check=False, capture=True)
    if p.returncode != 0:
        ui.msg("The settings were not accepted:\n\n" + (p.stdout or "") + (p.stderr or ""))
        return
    if login != "keep":
        cfg_args = [str(py), str(ROOT / "tools" / "configure.py"), "--config", str(ROOT / "config" / "gateway.json")]
        p = run(cfg_args + (["--set-user", login_user, "--password-stdin"] if login == "set" else ["--remove-user"]),
                check=False, capture=True, stdin=login_pass + "\n" if login == "set" else None)
        if p.returncode != 0:
            ui.msg("The settings login was not accepted:\n\n" + (p.stdout or "") + (p.stderr or ""))
            return
    if not DRY:
        (ROOT / "data").mkdir(exist_ok=True)
    for d in ("data", "config", ".private", ".venv"):
        chown_tree(ROOT / d, runas)

    ui.info("Test: one read-only refresh (up to 2 min)...")
    p = run([str(py), "-m", "fridge_gateway", "--config", "config/gateway.json", "--once"], check=False, capture=True,
            user=runas, timeout=150) if not DRY else run(["(test)"])
    result = summarize_once(p.stdout) if p.returncode == 0 else "The test refresh failed:\n" + (p.stderr or "")[-1200:]
    if mode != "off" and ui.yesno(result + "\n\nAlso run the DECS read test (2 cycles, about 30 s)?", default=False):
        q = run([str(py), "tools/decs_probe.py", "--config", "config/gateway.json", "--cycles", "2"],
                check=False, capture=True, user=runas, timeout=200)
        ui.text(((q.stdout or "") + (q.stderr or ""))[-6000:] or "(no output)", "DECS read test")

    install_unit(py, runas)
    if use_nginx:
        setup_nginx(ui, host_name, port)
    else:
        remove_nginx(quiet=True)
    if open_fw:
        fw_port = 80 if use_nginx else port
        for net in DEFAULT_RANGES.split():
            run(["ufw", "allow", "from", net, "to", "any", "port", str(fw_port), "proto", "tcp"], check=False)

    ui.info("Starting the service...")
    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", "fridge-gateway"])
    run(["systemctl", "restart", "fridge-gateway"])
    code = 200 if DRY else 0
    for _ in range(30):
        if DRY:
            break
        code = http_status("http://127.0.0.1:%d/healthz" % port)
        if code:
            break
        time.sleep(1.5)
    front = "" if not use_nginx else (" (no port)" if DRY or http_status("http://127.0.0.1/healthz") else " (nginx did not answer!)")
    suffix = "" if use_nginx else ":%d" % port
    if not re.match(r"^[\d.]+$", host_name):   # this machine opens the dashboard by name too
        set_hosts(LOCAL_IP, host_name)
    lines = ["Gateway: %s" % ("answers, HTTP %d" % code if code else "not answering yet: journalctl -u fridge-gateway"),
             "", "This machine:  http://%s%s/  or  http://127.0.0.1%s/%s" % (host_name, suffix, suffix, front)]
    lines += ["Other PCs:     http://%s%s/" % (ip, suffix) for ip in local_ips()]
    lines += ["By name:       http://%s%s/  (after a hosts entry on each viewer)" % (host_name, suffix), "",
              "Viewers need nothing installed. On a Linux viewer or the Pi run this setup and choose Viewer;",
              "on Windows run FridgeGateway-Setup.exe and choose Viewing PC.", "",
              "Logs: journalctl -u fridge-gateway -f     Settings: log in on the dashboard"]
    ui.text("\n".join(lines), "Gateway installed")


def summarize_once(stdout):
    try:
        d = json.loads(stdout)
        src = ", ".join("%s=%s" % kv for kv in (d.get("source") or {}).items())
        health = ", ".join("%s=%s" % kv for kv in (d.get("health") or {}).items())
        mxc = (d.get("temperatures_K") or {}).get("DRI-MIX-S")
        return "Test refresh OK\n\nsource: %s\nhealth: %s\nmixing chamber: %s K" % (src, health, mxc)
    except ValueError:
        return "Test refresh finished."


def install_unit(py, runas):
    write(UNIT, """[Unit]
Description=Proteox fridge gateway (read-only)
After=network-online.target
Wants=network-online.target

[Service]
User={user}
WorkingDirectory={root}
ExecStart={py} -m fridge_gateway --config {root}/config/gateway.json
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1
# To allow Settings changes from the dashboard, uncomment and restart (keep this file root-only):

[Install]
WantedBy=multi-user.target
""".format(user=runas, root=ROOT, py=py), 0o644)


def setup_nginx(ui, host_name, port):
    if not shutil.which("nginx"):
        ui.info("Installing nginx...")
        run(["apt-get", "install", "-y", "nginx"])
    conf = """# Written by backend/scripts/linux/setup.sh. Forwards everything to the read-only fridge gateway.
server {{
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name {host} _;

    location / {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 60s;
    }}
}}
""".format(host=host_name, port=port)
    write(NGINX_SITE, conf, 0o644)
    default = Path("/etc/nginx/sites-enabled/default")
    if default.is_symlink() or default.exists():
        run(["rm", "-f", str(default)])                 # stock welcome page also claims default_server
    if not DRY and not NGINX_LINK.exists():
        NGINX_LINK.symlink_to(NGINX_SITE)
    elif DRY:
        print("[dry-run] ln -s %s %s" % (NGINX_SITE, NGINX_LINK))
    if run(["nginx", "-t"], check=False, capture=True).returncode != 0:
        write(NGINX_SITE, conf.replace(" default_server", ""), 0o644)   # another site is the default: share port 80 by name
        run(["nginx", "-t"])
    run(["systemctl", "enable", "--now", "nginx"])
    run(["systemctl", "reload", "nginx"])


def remove_nginx(quiet=False):
    if NGINX_LINK.exists() or NGINX_LINK.is_symlink() or NGINX_SITE.exists():
        run(["rm", "-f", str(NGINX_LINK), str(NGINX_SITE)])
        if shutil.which("nginx"):
            run(["systemctl", "reload", "nginx"], check=False)


# ------------------------------------------------------------------------------------------ viewer
def setup_viewer(ui):
    current = hosts_ip(DEFAULT_HOST)
    ip = ui.input("Gateway PC address (for SD2: 130.209.177.88)", current or "")
    if not ip:
        return
    port = 80 if is_gateway("http://%s" % ip) else 8097 if is_gateway("http://%s:8097" % ip) else 0
    if not port and not ui.yesno("No gateway answered at %s on port 80 or 8097.\n\nAdd the hosts entry anyway?" % ip, default=False):
        return
    port = port or 80
    if ui.yesno("Map %s to %s in /etc/hosts?%s" % (DEFAULT_HOST, ip, "\n\n(currently %s; it will be replaced)" % current if current else "")):
        set_hosts(ip)
        host = DEFAULT_HOST
    else:
        host = ip
    url = "http://%s%s/" % (host, "" if port == 80 else ":%d" % port)
    msg = "Dashboard: %s" % url
    user = run_as_user()
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or Path("/home/%s/.config" % user).exists():
        if ui.yesno("Start the dashboard full screen (kiosk) when %s logs in to the desktop?" % user, default=False):
            kiosk_autostart(user, url)
            msg += "\n\nKiosk: starts at the next desktop login (scripts/linux/kiosk.sh)."
    ui.msg(msg + "\n\nRe-run this setup if the gateway PC's address changes.", "Viewer ready")


def hosts_ip(name):
    try:
        for line in HOSTS.read_text().splitlines():
            f = line.split("#", 1)[0].split()
            if len(f) > 1 and name.lower() in (x.lower() for x in f[1:]):
                return f[0]
    except OSError:
        pass
    return None


def set_hosts(ip, name=DEFAULT_HOST):
    lines = HOSTS.read_text().splitlines() if HOSTS.exists() else []
    keep = [l for l in lines if name.lower() not in [x.lower() for x in l.split("#", 1)[0].split()[1:]]]
    if ip:
        keep.append("%s   %s   # fridge gateway (read-only)" % (ip, name))
    if not DRY:
        shutil.copyfile(HOSTS, str(HOSTS) + ".bak-fridge")
    write(HOSTS, "\n".join(keep) + "\n")


def kiosk_autostart(user, url):
    home = Path(pwd.getpwnam(user).pw_dir) if not DRY else Path("/home/" + user)
    kiosk = ROOT / "scripts" / "linux" / "kiosk.sh"
    write(home / ".config/autostart/fridge-kiosk.desktop",
          "[Desktop Entry]\nType=Application\nName=Proteox kiosk\nExec=%s %s\nX-GNOME-Autostart-enabled=true\n" % (kiosk, url), 0o644, user)
    labwc = home / ".config/labwc/autostart"                     # Raspberry Pi OS Bookworm (Wayland)
    if labwc.parent.exists() and (DRY or str(kiosk) not in (labwc.read_text() if labwc.exists() else "")):
        old = labwc.read_text() if labwc.exists() and not DRY else ""
        write(labwc, old + "%s %s &\n" % (kiosk, url), 0o644, user)


# ------------------------------------------------------------------------------------------- tools
def status(ui):
    cfg = load_config()
    port = get(cfg, "server", "port", 8097)
    active = run(["systemctl", "is-active", "fridge-gateway"], check=False, capture=True).stdout.strip() if shutil.which("systemctl") else "?"
    lines = ["Service fridge-gateway: %s" % (active or "not installed"),
             "Gateway 127.0.0.1:%s/healthz: HTTP %s" % (port, http_status("http://127.0.0.1:%s/healthz" % port) or "no answer"),
             "nginx site: %s" % ("yes, port 80: HTTP %s" % (http_status("http://127.0.0.1/healthz") or "no answer") if NGINX_SITE.exists() else "no"),
             "DECS mode: %s   login: %s" % (get(cfg, "decsDirect", "mode", "?"), ", ".join(cred_keys(ROOT / ".private/decsvisa.env") or []) or "none"),
             "hosts: %s -> %s" % (DEFAULT_HOST, hosts_ip(DEFAULT_HOST) or "(no entry)"),
             "This machine: %s" % (" ".join(local_ips()) or "?")]
    ui.text("\n".join(lines), "Status")


def logs(ui):
    p = run(["journalctl", "-u", "fridge-gateway", "-n", "200", "--no-pager"], check=False, capture=True)
    ui.text((p.stdout or p.stderr or "(no log)")[-20000:], "Log (journalctl -u fridge-gateway)")


def remove(ui):
    choice = ui.menu("Remove", [("gateway", "Stop and remove the service, nginx site and ufw rules"),
                                ("viewer", "Remove the hosts entry and kiosk autostart"),
                                ("back", "Back")], default="back")
    if choice == "gateway" and ui.yesno("Remove the fridge-gateway service from this machine?\n\n"
                                        "Settings, the DECS login and the history database in backend/ are kept.", default=False):
        run(["systemctl", "disable", "--now", "fridge-gateway"], check=False)
        run(["rm", "-f", str(UNIT)])
        run(["systemctl", "daemon-reload"], check=False)
        remove_nginx()
        if shutil.which("ufw"):
            for port in ("80", "8097"):
                for net in DEFAULT_RANGES.split():
                    run(["ufw", "delete", "allow", "from", net, "to", "any", "port", port, "proto", "tcp"], check=False, capture=True)
        ui.msg("Removed. Start by hand with scripts/linux/start.sh, or run this setup again.")
    elif choice == "viewer":
        set_hosts(None)
        user = run_as_user()
        home = Path(pwd.getpwnam(user).pw_dir) if not DRY else Path("/home/" + user)
        run(["rm", "-f", str(home / ".config/autostart/fridge-kiosk.desktop")], check=False)
        ui.msg("hosts entry and kiosk autostart removed.")


def main():
    global DRY
    ap = argparse.ArgumentParser(description="Set up the read-only fridge gateway or a viewer.")
    ap.add_argument("--dry-run", action="store_true", help="print commands and file writes instead of doing them")
    ap.add_argument("--plain", action="store_true", help="plain prompts instead of whiptail/dialog")
    a = ap.parse_args()
    DRY = a.dry_run
    if not DRY and os.geteuid() != 0:
        print("Run with sudo:  sudo %s" % (ROOT / "scripts/linux/setup.sh"))
        return 1
    ui = make_ui(a.plain)
    actions = {"gateway": setup_gateway, "viewer": setup_viewer, "status": status, "logs": logs,
               "restart": lambda u: (run(["systemctl", "restart", "fridge-gateway"]), u.msg("Restarted.")),
               "remove": remove}
    while True:
        try:
            c = ui.menu("Proteox fridge gateway setup%s. Choose:" % (" (DRY RUN)" if DRY else ""), [
                ("gateway", "Install or update this machine as the gateway"),
                ("viewer", "Point this machine (or the Pi kiosk) at a gateway"),
                ("status", "Service, ports, health, hosts entry"),
                ("logs", "Show the gateway log"),
                ("restart", "Restart the gateway (after editing config/gateway.json)"),
                ("remove", "Remove the gateway or the viewer settings"),
                ("quit", "Quit")], default="status" if UNIT.exists() else "gateway")
        except (KeyboardInterrupt, EOFError):
            return 0
        if c in ("quit", ""):
            return 0
        try:
            actions[c](ui)
        except KeyboardInterrupt:
            continue
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            ui.msg("Stopped: %s" % exc, "Error")
        if a.plain and not sys.stdin.isatty():
            return 0


if __name__ == "__main__":
    sys.exit(main())
