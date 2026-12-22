# Deploying at proteox.quantcore.co.uk

## Layout

```text
SD2 (130.209.177.88, fridge LAN 192.168.1.241)
    existing Proteox Dashboard 8088/8090 + bridge - unchanged

Gateway PC (SD2 itself, or any PC that can reach SD2 / the DECS router 192.168.1.254)
    FridgeGateway service
       port 80  -> the dashboards and /api (http.sys on Windows, nginx on Linux)
       127.0.0.1:8097 -> the gateway (this machine only)

Viewing PCs + Pi 7" kiosk
    browser -> http://proteox.quantcore.co.uk/   (or http://<gateway IP>/)
```

- **One gateway serves everyone.** Viewing PCs install nothing and run nothing; a browser is enough.
- **The page talks back to its own server.** It is served by the gateway, so it always calls the gateway it came from. Settings inside the webapp choose where the *gateway* reads from (DECS, SD2), not where the browser connects.
- **No separate web server.** The gateway serves the dashboard (`web/`) itself at `/`. Port 80 is handled by the service (Windows) or nginx (Linux), and both installers set that up.

## A. Gateway PC

### Windows

1. Copy `FridgeGateway-Setup-<version>.exe` to the PC. Build it with `installer\windows\build.ps1`; it ends up in `installer\windows\dist\`.
2. Also bring `decsvisa.env`. It is in `Documents\Proteox Dashboard\.private\` on SD2. Use a USB stick or a share, never email.
   - On SD2 itself, setup finds it automatically.
3. On SD2 only, close the old `start.cmd` window first. It holds port 8097, and setup will say so if it is still open.
4. Right-click the exe › **Run as administrator** › **Gateway PC**. The wizard asks for:
   - **Folder:** `C:\FridgeGateway`.
   - **DECS mode:** `failover` on SD2, `primary` on a PC on the fridge LAN. Setup picks the right default.
   - **Addresses:** the defaults are the lab's.
   - **DECS login:** copy `decsvisa.env`, keep the installed one, or type it.
   - **Settings login:** the user name and password for changing the gateway's settings from the dashboard. It never gives control of the fridge.
   - **Web access:** port 80 (recommended), the dashboard name, and the firewall for campus and VPN.
   - **Install:** setup copies the files, writes the settings and runs a one-refresh read-only test. Optionally it also runs the DECS read test. Then it installs and starts the service and checks that it answers.
5. Setup also maps the dashboard name to `127.80.0.1` in this PC's hosts file and adds a desktop shortcut, so `http://proteox.quantcore.co.uk/` works on the gateway PC itself. `127.80.0.1` is a spare loopback address (Web access page, "Name points to"), so `localhost` and `127.0.0.1` are left alone for other work. The last page shows the addresses: `http://<this PC's IP>/` for other PCs.

**Changing settings:** log in on the dashboard (top right), then the gear. The setup is only needed for the ports, the DECS login, the settings login and updates.

**Updating:** run a newer setup on the same PC and choose **Update this gateway PC**. Settings, both logins, history and logs are kept.

**Removing:** use Settings › Apps › *Proteox fridge gateway (read-only)*.

**Scripted installs (IT):**

```bat
FridgeGateway-Setup.exe /quiet /creds=\\share\decsvisa.env /mode=primary /setuser=lab /passwordfile=C:\temp\pw.txt
```

The log goes to `%TEMP%\FridgeGateway-Setup.log`, and exit code 0 means success. All the options are listed at the top of `installer/windows/Setup.cs`.

### Linux / Raspberry Pi OS

```bash
sudo tar -xzf fridge-gateway-<version>-linux.tar.gz -C /opt && sudo chown -R $USER /opt/fridge-gateway-<version>
sudo bash /opt/fridge-gateway-<version>/backend/scripts/linux/setup.sh      # choose "gateway"
```

The menu asks the same questions as the Windows wizard. It then:

- creates `backend/.venv` with autobahn;
- runs the read-only test;
- installs the systemd unit `fridge-gateway`;
- optionally installs nginx on port 80 and adds ufw rules.

**Status, Logs, Restart and Remove** are in the same menu. `setup.sh --dry-run` shows every step without changing anything.

## B. Viewing PCs

A browser pointed at `http://<gateway IP>/` already works. The steps below only add the name and a shortcut.

| Windows | Linux / Pi |
|---|---|
| `FridgeGateway-Setup.exe` › **Viewing PC** › type the gateway IP › **Test** › **Apply** | `sudo backend/scripts/linux/setup.sh` › **viewer** |

The viewer setup:

1. Checks that the gateway answers.
2. Writes one hosts line, replacing an older one and keeping `hosts.bak-fridge`:

   ```text
   <gateway IP>   proteox.quantcore.co.uk   # fridge gateway (read-only)
   ```

3. Adds a desktop shortcut on Windows, or the full-screen kiosk at login on the Pi.

To edit hosts by hand instead:

- **Windows:** run Notepad as Administrator and open `C:\Windows\System32\drivers\etc\hosts`, then run `ipconfig /flushdns`.
- **Linux:** `sudo nano /etc/hosts`.

### When to update hosts

- Add the entry only after `http://<gateway IP>/` works from that viewing machine. Then a later failure on the name can only be the hosts entry.
- Run the viewer setup again whenever the gateway IP changes. Until IT reserves the address, DHCP may change it after a reboot. If the name stops working but the IP still works, the IP has changed.
- `proteox.quantcore.co.uk` has no public DNS record, so without a hosts entry (or an IT DNS record) browsers show `DNS_PROBE_FINISHED_NXDOMAIN`.
- Remove the entries once IT adds a DNS A record for `proteox.quantcore.co.uk`. Ask for a fixed or reserved address for the gateway PC at the same time.

Notes:

- `quantcore.co.uk` is a public domain. A hosts entry overrides it only on that one machine.
- Use **http**; there is no TLS certificate yet. HTTPS can be added later in front of port 80.
- Keep `8088`, `8089`, `8090`, `5001`, `5443`, `8890`, `5433` and `33576` free on SD2. They belong to the existing dashboard.

## Safety

The gateway and dashboards are read-only:

- HTTP GET only upstream.
- DECS getters from a fixed allowlist.
- No control claim and no `set_*` calls.
- "Hold to claim control" is greyed out. The login changes the gateway's own settings only.
- The loopback VISA socket 33576 is never used.

The only POST routes change the gateway's own settings file. They need the settings login.
