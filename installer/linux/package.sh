#!/usr/bin/env bash
# Makes installer/linux/dist/fridge-gateway-<version>-linux.tar.gz: the gateway, the dashboards and the
# docs. Unpack anywhere (e.g. /opt) and run  sudo fridge-gateway-<version>/backend/scripts/linux/setup.sh
# Pure Python, so the same archive works on x86-64 and on the Raspberry Pi.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VER="${1:-$(head -n1 "$ROOT/version.txt" | tr -d '\r ')}"
OUT="$ROOT/installer/linux/dist"
NAME="fridge-gateway-$VER"
mkdir -p "$OUT"
cd "$ROOT"
tar -czf "$OUT/$NAME-linux.tar.gz" \
  --transform "s,^,$NAME/," \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.venv' --exclude='.private' \
  --exclude='backend/data' --exclude='backend/config/gateway.json' --exclude='*.sqlite3*' \
  backend web docs README.md DEV.md version.txt
echo "$OUT/$NAME-linux.tar.gz"
