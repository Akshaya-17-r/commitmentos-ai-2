#!/usr/bin/env sh
cd "$(dirname "$0")"
[ -f backend/.env ] || { echo "Run ./setup.sh first."; exit 1; }
(cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload) &
API=$!
trap 'kill $API' EXIT INT TERM
cd frontend && npm run dev
