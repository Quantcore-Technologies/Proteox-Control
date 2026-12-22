#!/usr/bin/env bash
# Pi 7" touch kiosk: open a dashboard full-screen. Add to autostart, e.g.
#   ~/.config/autostart/fridge-kiosk.desktop  ->  Exec=/path/to/kiosk.sh
# Usage: kiosk.sh [URL]   default http://proteox.quantcore.co.uk/  (needs the hosts entry)
URL="${1:-http://proteox.quantcore.co.uk/}"
BROWSER="$(command -v chromium-browser || command -v chromium || command -v firefox)"
xset s off -dpms 2>/dev/null || true          # keep the screen on
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --incognito --check-for-update-interval=31536000 "$URL"
