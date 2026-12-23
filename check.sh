#!/usr/bin/env bash
# Checks every real connection and saves backend/connection-report.json.
cd "$(dirname "$0")/backend" && .venv/bin/python -m scripts.check_connections
