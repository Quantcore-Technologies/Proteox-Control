#!/usr/bin/env bash
# Run the gateway in the foreground (Ctrl+C to stop). Optional arg: config path.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
. "$ROOT/scripts/linux/_python.sh"
CFG="${1:-config/gateway.json}"
[ -f "$CFG" ] || cp config/gateway.example.json "$CFG"
echo "Using $PY  config $CFG"
exec $PY -m fridge_gateway --config "$CFG"
