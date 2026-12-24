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
