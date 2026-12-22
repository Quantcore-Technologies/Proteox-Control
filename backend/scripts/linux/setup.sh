#!/usr/bin/env bash
# One entry point for Linux / Raspberry Pi OS: a text menu that sets up this machine as the gateway
# (Python environment, settings, DECS login, test, systemd service, nginx on port 80, ufw) or as a viewer
# (hosts entry, Pi kiosk), and shows status, logs, restart and remove.
#
#   sudo backend/scripts/linux/setup.sh            menu (whiptail)
#   backend/scripts/linux/setup.sh --dry-run       show what it would do, change nothing
#   sudo backend/scripts/linux/setup.sh --plain    plain prompts instead of the menu boxes
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
command -v python3 >/dev/null || { echo "python3 is needed: sudo apt install python3"; exit 1; }
if ! command -v whiptail >/dev/null && ! command -v dialog >/dev/null && [ "$(id -u)" = 0 ]; then
  apt-get install -y whiptail >/dev/null 2>&1 || true
fi
exec python3 "$HERE/fridge_setup.py" "$@"
