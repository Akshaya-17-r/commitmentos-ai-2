"""Go-live check for Zoom: Server-to-Server apps must name a host user (Zoom's docs), so check.bat says so."""
import httpx

from app import doctor, zoom
from app.config import get_settings


def _zoom(monkeypatch, host, users_status):
    s = get_settings()
    for k, v in (("zoom_account_id", "acc"), ("zoom_client_id", "zc"), ("zoom_client_secret", "zs"), ("zoom_host", host)):
        monkeypatch.setattr(s, k, v)

    def fake(req):
        if req.url.host == "zoom.us":
            return httpx.Response(200, json={"access_token": "zt", "expires_in": 3600})
        assert req.url.path == f"/v2/users/{host}"
        return httpx.Response(users_status, json={"code": 1001, "message": "User does not exist"} if users_status == 404 else {"id": "u1"})
    monkeypatch.setattr(zoom, "transport", httpx.MockTransport(fake))
    zoom._token.update(value=None, until=0)  # noqa: SLF001


def test_zoom_check_needs_a_host(monkeypatch):
    _zoom(monkeypatch, "", 200)
    r = doctor.check_zoom()
    assert r["state"] == "warn" and "ZOOM_HOST" in r["fix"]
    _zoom(monkeypatch, "giri@example.com", 200)
    assert doctor.check_zoom()["state"] == "ok"
    _zoom(monkeypatch, "nobody@example.com", 404)
    r = doctor.check_zoom()
    assert r["state"] == "fail" and "nobody@example.com" in r["detail"]


# ---- holiday/leave import must never crash on odd files or odd AI answers ----

def _xlsx(rows):
    import io, openpyxl
    wb = openpyxl.Workbook(); ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def test_import_survives_odd_ai_answers(client, monkeypatch):
    from app import sheetimport as si
    data = _xlsx([["Date", "Holiday"], ["26-01-2027", "Republic Day"]])
    odd = [[], {"kind": "holidays", "holidays": ["junk", 5]}, {"kind": "holidays", "holidays": [{"sheet": "Sheet", "row": [2], "date": "x"}]},
           {"kind": "leave", "leaves": [{"sheet": "Sheet", "row": 2, "employee": 5, "start_date": "2027-01-26", "end_date": None, "type": 3,
                                         "half_day": "yes", "reason": 3}], "notes": "abc"}, {"kind": "weird"}]
    for o in odd:
        monkeypatch.setattr(si, "ai_read", lambda *a, o=o, **k: o)
        for kind in ("auto", "holidays", "leave"):
            res = si.analyse("h.xlsx", data, kind)
            assert res["kind"] in ("holidays", "leave")
    monkeypatch.setattr(si, "ai_read", lambda *a, **k: [])
    res = si.analyse("h.xlsx", data, "holidays")
    assert res["used_ai"] is False and res["ai_error"] and res["rows"][0]["date"] == "2027-01-26"  # fell back to the built-in reader


def test_import_reads_csv_in_any_encoding(client):
    from app import sheetimport as si
    res = si.analyse("h.csv", b"Date,Holiday\n26-01-2027,R\x81\x8d\n", "holidays")
    assert res["rows"][0]["date"] == "2027-01-26"


def test_unexpected_error_answers_json(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app()
    def boom():
        raise RuntimeError("bug")
    app.add_api_route("/api/test-boom", boom)
    app.router.routes.insert(0, app.router.routes.pop())  # ahead of the website catch-all
    r = TestClient(app, raise_server_exceptions=False).get("/api/test-boom")
    assert r.status_code == 500
    assert "Something went wrong on the server" in r.json()["detail"]


def test_timezone_works_without_system_tz_database():
    """Windows has no /usr/share/zoneinfo; the tzdata package must supply Asia/Kolkata."""
    import subprocess, sys
    r = subprocess.run([sys.executable, "-c", "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Kolkata'); print('ok')"],
                       env={"PYTHONTZPATH": "/nonexistent"}, capture_output=True, text=True)
    assert r.stdout.strip() == "ok", "Install tzdata (it is in requirements.txt): " + r.stderr[-200:]
