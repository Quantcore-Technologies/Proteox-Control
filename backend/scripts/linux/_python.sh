# Sourced by the other scripts. Sets PY. Order: $FG_PYTHON, conda env "fridge-gateway", ./.venv, python3.
if [ -n "${FG_PYTHON:-}" ]; then
  PY="$FG_PYTHON"
elif command -v conda >/dev/null 2>&1 && conda env list 2>/dev/null | grep -q '^fridge-gateway '; then
  PY="$(conda env list | awk '$1=="fridge-gateway"{print $NF}')/bin/python"
elif [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
else
  PY="python3"
fi
