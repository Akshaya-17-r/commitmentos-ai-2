#!/usr/bin/env sh
# Phone mode: the API plus the built website over HTTPS on your Wi-Fi (port 5174).
# Anyone on the same Wi-Fi can reach the sign-in page while this runs. Ctrl+C stops it.
cd "$(dirname "$0")"
[ -f backend/.env ] || { echo "Run ./setup.sh first."; exit 1; }
(cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000) &
API=$!
trap 'kill $API' EXIT INT TERM
echo 'Open the "Network: https://..." address below on your phone. It warns once about the certificate made on this computer.'
cd frontend && COS_PHONE=1 npm run phone
