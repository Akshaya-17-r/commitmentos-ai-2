#!/usr/bin/env sh
# CommitmentOS - one-time setup on macOS/Linux. Needs Python 3.11+ and Node.js 20+.
set -e
cd "$(dirname "$0")/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements-dev.txt
.venv/bin/python scripts/init_env.py
cd ../frontend && npm install
echo "Setup done. Check MONGODB_URI in backend/.env, then run ./start.sh"
