"""Phase 17: security hardening."""
import io
import json
import time
import zipfile
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import security
from app.config import get_settings
from app.db import get_db
from app.google import decrypt

from .conftest import H, post
from .test_phase10 import as_, people


def test_totp_matches_the_standard():
    # RFC 6238 test vectors (SHA-1 secret "12345678901234567890"), last 6 of the 8-digit values
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert security.totp_at(secret, 59 // 30) == "287082"
    assert security.totp_at(secret, 1111111109 // 30) == "081804"
    assert security.totp_at(secret, 2000000000 // 30) == "279037"
    now = 1111111109.0
    assert security.totp_check(secret, "081804", at=now) == 1111111109 // 30
    assert security.totp_check(secret, "081 804", at=now + 30) is not None  # one step of clock drift, spaces ignored
    assert security.totp_check(secret, "081804", last_step=1111111109 // 30, at=now) is None  # no replay
    assert security.totp_check(secret, "000000", at=now) is None
    assert len(set(security.recovery_codes())) == 8


def _code(user_id: str, offset: int = 0) -> str:
    tf = get_db().users.find_one({"_id": user_id})
    sec = decrypt((tf.get("twofa") or tf["twofa_pending"])["secret"])
    return security.totp_at(sec, int(time.time() // 30) + offset)


def _enable(client, user_id):
    s = post(client, "/api/auth/2fa/setup", {}).json()
    assert s["uri"].startswith("otpauth://totp/CommitmentOS:") and "secret=" in s["uri"]
    assert post(client, "/api/auth/2fa/enable", {"code": "123456"}).status_code == 422
    r = post(client, "/api/auth/2fa/enable", {"code": _code(user_id)}).json()
    assert r["enabled"] and len(r["recovery_codes"]) == 8
    return r["recovery_codes"]


def test_two_step_sign_in(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    codes = _enable(client, ids["e1"])
    assert "secret" not in json.dumps(client.get("/api/auth/me").json()).lower().replace("twofa", "")
    post(client, "/api/auth/logout")
    r = post(client, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"}).json()
    assert r == {"needs_2fa": True}
    assert client.get("/api/auth/me").status_code == 401  # the password alone doesn't sign you in
    assert post(client, "/api/auth/2fa/verify", {"code": "000000"}).status_code == 401
    # the code the app showed most recently was used when turning it on, so wait for the next step
    get_db().users.update_one({"_id": ids["e1"]}, {"$set": {"twofa.last_step": int(time.time() // 30) - 1}})
    me = post(client, "/api/auth/2fa/verify", {"code": _code(ids["e1"])}).json()
    assert me["name"] == "Divya Dev" and me["twofa"]["enabled"]
    assert client.get("/api/tasks").status_code == 200
    # a recovery code works once
    post(client, "/api/auth/logout")
    post(client, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"})
    r = post(client, "/api/auth/2fa/verify", {"recovery_code": codes[0].upper()}).json()
    assert r["recovery_left"] == 7
    post(client, "/api/auth/logout")
    post(client, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"})
    assert post(client, "/api/auth/2fa/verify", {"recovery_code": codes[0]}).status_code == 401
    # five wrong codes end the attempt
    for _ in range(4):
        post(client, "/api/auth/2fa/verify", {"code": "111111"})
    assert post(client, "/api/auth/2fa/verify", {"code": "111111"}).status_code == 429
    assert post(client, "/api/auth/2fa/verify", {"code": _code(ids["e1"])}).status_code == 401  # must sign in again


def test_required_roles_and_hr_reset(client, org, monkeypatch):
    ids = people(client, org)
    monkeypatch.setattr(get_settings(), "require_2fa_roles", "hr,team_lead")
    as_(client, "T001", "Arjun1234")
    me = client.get("/api/auth/me").json()
    assert me["must_setup_2fa"] and client.get("/api/tasks").status_code == 403
    _enable(client, ids["tl"])
    assert client.get("/api/tasks").status_code == 200
    tf_code = _code(ids["tl"], 1)
    assert post(client, "/api/auth/2fa/disable", {"password": "Arjun1234", "code": tf_code}).status_code == 403  # required for leads
    as_(client, "E001", "Divya1234")
    assert client.get("/api/tasks").status_code == 200  # employees aren't required
    monkeypatch.setattr(get_settings(), "require_2fa_roles", "")
    post(client, "/api/auth/logout")
    assert post(client, "/api/auth/login", {"identifier": "hr001", "password": "Strong123"}).json()["name"]
    hr_id = get_db().users.find_one({"employee_id": "HR001"})["_id"]
    assert post(client, f"/api/users/{hr_id}/reset-2fa", {}).status_code == 422  # not your own
    assert post(client, f"/api/users/{ids['tl']}/reset-2fa", {}).json()["ok"]
    assert "twofa" not in get_db().users.find_one({"_id": ids["tl"]})


def test_sessions_list_end_and_password_change(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    other = TestClient(client.app, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/130"})
    assert post(other, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"}).status_code == 200
    mine = client.get("/api/auth/sessions").json()["items"]
    assert len(mine) == 2 and sum(s["current"] for s in mine) == 1 and any(s["device"] == "Chrome on Android" for s in mine)
    phone = next(s for s in mine if not s["current"])
    assert client.delete(f"/api/auth/sessions/{phone['id']}", headers=H).json()["ok"]
    assert other.get("/api/auth/me").status_code == 401  # ended from the laptop
    post(other, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"})
    assert post(client, "/api/auth/sessions/sign-out-others", {}).json()["ended"] == 1
    assert other.get("/api/auth/me").status_code == 401 and client.get("/api/auth/me").status_code == 200
    cookie = client.cookies.get("cos_session")
    post(client, "/api/auth/logout")
    client.cookies.set("cos_session", cookie)
    assert client.get("/api/auth/me").status_code == 401  # a copied cookie is useless after signing out


def test_network_limit(client, org, monkeypatch):
    people(client, org)
    monkeypatch.setattr(get_settings(), "ip_max_failures", 3)
    post(client, "/api/auth/logout")
    for ident in ("nobody", "E001", "E002"):
        assert post(client, "/api/auth/login", {"identifier": ident, "password": "wrong-password"}).status_code == 401
    r = post(client, "/api/auth/login", {"identifier": "E001", "password": "Divya1234"})
    assert r.status_code == 429  # even the right password waits once a network has guessed too often
    assert get_db().audit_log.find_one({"action": "login_throttled"})


def test_export_my_data_has_no_secrets(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    _enable(client, ids["e1"])
    post(client, "/api/tasks", {"title": "Book flights"})
    r = client.get("/api/me/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert {"profile.json", "tasks.json", "leave.json", "timesheets.json", "README.txt"} <= set(z.namelist())
    blob = "".join(z.read(n).decode() for n in z.namelist())
    assert "Book flights" in blob and "password_hash" not in blob and "argon2" not in blob and "recovery_hashes" not in blob
    assert get_db().users.find_one({"_id": ids["e1"]})["twofa"]["secret"] not in blob


def test_remove_former_employee_data(client, org):
    ids = people(client, org)
    db = get_db()
    now = datetime.now(timezone.utc)
    db.tasks.insert_many([{"_id": "m1", "user_id": ids["e2"], "title": "From inbox", "source": "gmail", "status": "open", "created_at": now},
                          {"_id": "m2", "user_id": ids["e2"], "title": "Project work", "source": "project", "status": "done", "created_at": now}])
    db.emails.insert_one({"_id": "em", "user_id": ids["e2"], "gmail_id": "g", "subject": "Salary"})
    db.timesheets.insert_one({"_id": f"{ids['e2']}:2026-12-14", "user_id": ids["e2"], "week": "2026-12-14", "status": "approved"})
    as_(client, "hr001", "Strong123")
    assert post(client, f"/api/users/{ids['e2']}/erase", {"confirm_employee_id": "E002"}).status_code == 409  # still active
    post(client, f"/api/users/{ids['e2']}/status", {"active": False})
    assert post(client, f"/api/users/{ids['e2']}/erase", {"confirm_employee_id": "E001"}).status_code == 422
    r = post(client, f"/api/users/{ids['e2']}/erase", {"confirm_employee_id": "e002"}).json()
    assert r["removed"]["emails"] == 1 and r["removed"]["tasks_from_inbox_or_chats"] == 1
    u = db.users.find_one({"_id": ids["e2"]})
    assert u["name"].startswith("Former employee") and u["email"].endswith("@invalid.local") and u["erased_at"]
    assert db.tasks.find_one({"_id": "m2"}) and not db.tasks.find_one({"_id": "m1"}) and db.timesheets.find_one({"user_id": ids["e2"]})
    assert post(client, f"/api/users/{ids['e2']}/erase", {"confirm_employee_id": "E002"}).status_code == 409


def test_security_headers(client, org):
    r = client.get("/api/auth/status")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
