#!/usr/bin/env bash
# Smoke-test a running gateway. Usage: check.sh [base URL]   (default http://127.0.0.1:8097)
# From a viewing machine use http://proteox.quantcore.co.uk:8097 to confirm the hosts entry.
BASE="${1:-http://127.0.0.1:8097}"
for p in /healthz /api/health /api/limits /; do
  curl --noproxy '*' -s -o /dev/null -m 10 -w "$p -> HTTP %{http_code}  %{time_total}s\n" "$BASE$p"
done
echo "--- /api/live (first 600 chars)"
curl --noproxy '*' -s -m 10 "$BASE/api/live" | head -c 600; echo
echo "Open $BASE/ in a browser."
