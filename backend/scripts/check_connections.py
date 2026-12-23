"""Check every real connection and write backend/connection-report.json (no secrets in it).

Run from the backend folder, with the venv active:   python -m scripts.check_connections
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, doctor  # noqa: E402

ICON = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "skip": "SKIP"}

if __name__ == "__main__":
    db.connect()
    rep = doctor.run()
    for c in rep["checks"]:
        print(f"[{ICON[c['state']]}] {c['name']}: {c['detail']}")
        if c["fix"] and c["state"] != "ok":
            print(f"        -> {c['fix']}")
    s = rep["summary"]
    print(f"\n{s['ok']} ok, {s['warn']} to look at, {s['fail']} failing, {s['skip']} not set up. Saved to {doctor.REPORT}")
    sys.exit(1 if s["fail"] else 0)
