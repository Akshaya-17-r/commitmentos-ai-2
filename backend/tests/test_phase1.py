from .conftest import H, post


def sign_in(c, ident, pw):
    return post(c, "/api/auth/login", {"identifier": ident, "password": pw})


def first_login(c, ident, temp, new="NewPass123"):
    assert sign_in(c, ident, temp).status_code == 200
    r = post(c, "/api/auth/change-password", {"current_password": temp, "new_password": new})
    assert r.status_code == 200, r.text
    return new


def test_setup_only_once(client):
    assert client.get("/api/auth/status").json() == {"needs_setup": True}
    body = {"employee_id": "hr1", "name": "HR One", "email": "hr@example.com", "password": "Strong123"}
    assert post(client, "/api/auth/setup", body).status_code == 201
    assert client.get("/api/auth/status").json() == {"needs_setup": False}
    assert post(client, "/api/auth/setup", {**body, "employee_id": "hr2", "email": "b@example.com"}).status_code == 409


def test_weak_setup_password_rejected(client):
    r = post(client, "/api/auth/setup", {"employee_id": "hr1", "name": "HR", "email": "hr@example.com", "password": "aaaaaaaa"})
    assert r.status_code == 422


def test_login_by_employee_id_email_and_phone(client, org):
    for ident in ("HR001", "hr001", "ASHA@CORP.example.com", "9876543210", "+91 98765 43210"):
        r = sign_in(client, ident, "Strong123")
        assert r.status_code == 200, ident
        assert r.json()["role"] == "hr"


def test_wrong_password_and_lockout(client, org):
    for _ in range(5):
        assert sign_in(client, "HR001", "wrong-pass1").status_code == 401
    assert sign_in(client, "HR001", "Strong123").status_code == 423


def test_csrf_header_required(client, org):
    r = client.post("/api/auth/login", json={"identifier": "HR001", "password": "Strong123"})
    assert r.status_code == 403


def test_temporary_password_must_be_changed(client, org):
    ids, temps = org
    assert sign_in(client, "E001", temps["e1"]).json()["must_change_password"] is True
    assert client.get("/api/dashboard").status_code == 403
    first_login(client, "E001", temps["e1"])
    assert client.get("/api/dashboard").status_code == 200


def test_role_dashboards(client, org):
    ids, temps = org
    first_login(client, "E001", temps["e1"])
    d = client.get("/api/dashboard").json()
    assert d["role"] == "employee" and d["team_lead"]["name"] == "Arjun Lead" and d["manager"]["name"] == "Meera Manager"
    assert [m["name"] for m in d["teammates"]] == ["Ravi Dev"]

    first_login(client, "T001", temps["tl"])
    d = client.get("/api/dashboard").json()
    assert d["role"] == "team_lead" and d["stats"]["team_size"] == 2

    first_login(client, "M001", temps["mgr"])
    d = client.get("/api/dashboard").json()
    assert d["stats"]["team_leads"] == 1 and d["stats"]["employees"] == 2 and d["teams"][0]["members"] == 2

    sign_in(client, "HR001", "Strong123")
    d = client.get("/api/dashboard").json()
    assert d["stats"]["total"] == 6 and d["stats"]["pending_first_login"] == 2
    assert d["stats"]["employees_without_team_lead"] == 1


def test_only_hr_manages_users(client, org):
    ids, temps = org
    first_login(client, "M001", temps["mgr"])
    assert client.get("/api/users").status_code == 403
    assert post(client, "/api/users", {"employee_id": "X1", "name": "X", "email": "x@example.com", "role": "hr",
                                       "department": "D", "designation": "D"}).status_code == 403


def test_directory_is_scoped(client, org):
    ids, temps = org
    first_login(client, "E001", temps["e1"])
    names = {p["name"] for p in client.get("/api/people").json()["items"]}
    assert names == {"Divya Dev", "Ravi Dev", "Arjun Lead", "Meera Manager"}
    assert "Outside Person" not in names


def test_duplicate_email_rejected(client, org):
    sign_in(client, "HR001", "Strong123")
    r = post(client, "/api/users", {"employee_id": "E777", "name": "Copy", "email": "divya@corp.example.com", "role": "employee",
                                    "department": "Engineering", "designation": "Dev"})
    assert r.status_code == 409 and "email" in r.json()["detail"]


def test_deactivate_signs_user_out(client, org):
    ids, temps = org
    first_login(client, "E002", temps["e2"])
    employee_cookie = client.cookies.get("cos_session")
    sign_in(client, "HR001", "Strong123")
    assert post(client, f"/api/users/{ids['e2']}/status", {"active": False}).status_code == 200
    client.cookies.set("cos_session", employee_cookie)
    assert client.get("/api/auth/me").status_code == 401
    assert sign_in(client, "E002", "NewPass123").status_code == 403


def test_cannot_remove_team_lead_with_team(client, org):
    ids, _ = org
    sign_in(client, "HR001", "Strong123")
    r = client.patch(f"/api/users/{ids['tl']}", json={"role": "employee"}, headers=H)
    assert r.status_code == 422 and "team members" in r.json()["detail"]


def test_reset_password_gives_new_temporary_password(client, org):
    ids, temps = org
    sign_in(client, "HR001", "Strong123")
    temp = post(client, f"/api/users/{ids['e1']}/reset-password").json()["temporary_password"]
    assert sign_in(client, "E001", temps["e1"]).status_code == 401
    assert sign_in(client, "E001", temp).json()["must_change_password"] is True


def test_last_hr_cannot_be_demoted(client, org):
    sign_in(client, "HR001", "Strong123")
    me = client.get("/api/auth/me").json()
    r = client.patch(f"/api/users/{me['id']}", json={"role": "employee"}, headers=H)
    assert r.status_code == 422
