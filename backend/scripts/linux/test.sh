#!/usr/bin/env bash
# Tests, in increasing order of contact with the real system (all read-only):
#   test.sh        1) unit tests (no network)  2) one live refresh, prints a summary
#   test.sh decs   3) also the bounded DECS session probe (needs .private/decsvisa.env + fridge LAN)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
. "$ROOT/scripts/linux/_python.sh"
echo "=== 1/3 unit tests";              $PY -m unittest discover -s tests -t .
echo "=== 2/3 one live refresh (GET)";  $PY -m fridge_gateway --config config/gateway.json --once
if [ "${1:-}" = "decs" ]; then
  echo "=== 3/3 DECS read-only probe";   $PY tools/decs_probe.py --config config/gateway.json --cycles 2
else
  echo "=== 3/3 skipped (run: test.sh decs)"
fi
echo "ALL PASSED"
