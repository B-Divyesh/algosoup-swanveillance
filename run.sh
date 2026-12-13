#!/bin/sh
# One-step start: creates the virtualenv on first run.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
exec .venv/bin/python server.py "$@"
