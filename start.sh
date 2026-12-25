#!/bin/bash
# The first run creates .venv and installs packages. Later runs start right away.
set -e
cd "$(dirname "$0")"
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3.9 or later was not found. You can install it with: brew install python@3.12"
  exit 1
fi
if ! cmp -s requirements.txt .venv/installed.txt 2>/dev/null; then
  echo "Installing required packages..."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
  cp requirements.txt .venv/installed.txt
fi
exec .venv/bin/python -m puppeteer "$@"
