#!/usr/bin/env sh
# CommitmentOS v3 - one-time setup on macOS/Linux. Needs Python 3.11+ and Node.js 20+.
set -e
cd "$(dirname "$0")/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements-dev.txt
if [ ! -f .env ]; then
  cp .env.example .env
  .venv/bin/python -c "import secrets,re,pathlib;p=pathlib.Path('.env');p.write_text(re.sub(r'(?m)^JWT_SECRET=.*$','JWT_SECRET='+secrets.token_urlsafe(48),p.read_text()))"
  echo "Created backend/.env with a new random JWT_SECRET."
fi
cd ../frontend && npm install
echo "Setup done. Check MONGODB_URI in backend/.env, then run ./start.sh"
