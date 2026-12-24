"""Phase 10: projects, Kanban, milestones, Jira link, health, AI report. AI faked; MongoDB is mongomock."""
import json
from datetime import date, timedelta

import httpx

from app import ai, followups, jira
from app.db import get_db

from .conftest import H, post
from .test_phase1 import first_login
from .test_phase7 import DIVYA, FakeJira, issue

T = date.today()
D = lambda n: (T + timedelta(days=n)).isoformat()  # noqa: E731


def as_(c, ident, pw):
    post(c, "/api/auth/logout")
    assert post(c, "/api/auth/login", {"identifier": ident, "password": pw}).status_code == 200


def people(client, org):
    ids, temps = org
    for key, ident, pw in (("tl", "T001", "Arjun1234"), ("e1", "E001", "Divya1234"), ("e2", "E002", "Ravi12345"), ("mgr", "M001", "Meera1234")):
        post(client, "/api/auth/logout")
        first_login(client, ident, temps[key], pw)
    return ids


def test_project_board_and_permissions(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/projects", {"name": "x y"}).status_code == 403  # employees can't create
    as_(client, "T001", "Arjun1234")
    assert post(client, "/api/projects", {"name": "Nimbus refunds", "member_ids": [ids["other"]]}).status_code == 404  # not their person
    p = post(client, "/api/projects", {"name": "Nimbus refunds v2", "member_ids": [ids["e1"], ids["e2"]], "end_date": D(30)}).json()
    assert p["key"] == "NRV" and p["can_manage"] and p["health"]["level"] == "green"
    pid = p["id"]
    ms = post(client, f"/api/projects/{pid}/milestones", {"name": "Beta", "due_date": D(10)}).json()
    t1 = post(client, f"/api/projects/{pid}/tasks", {"title": "Design refund API", "assignee_id": ids["e1"], "due_date": D(3), "milestone_id": ms["id"]}).json()
    t2 = post(client, f"/api/projects/{pid}/tasks", {"title": "Write load test"}).json()
    assert post(client, f"/api/projects/{pid}/tasks", {"title": "Bad", "assignee_id": ids["other"]}).status_code == 422
    # Divya (member) moves her card and sees it in My tasks; she can't edit the project
    as_(client, "E001", "Divya1234")
    assert "gave you" in client.get("/api/notifications").json()["items"][0]["title"]
    r = client.patch(f"/api/projects/{pid}/tasks/{t1['id']}", json={"column": "review"}, headers=H).json()
    assert r["column"] == "review" and r["status"] == "in_progress"
    mine = {t["title"]: t for t in client.get("/api/tasks").json()["items"]}
    assert mine["Design refund API"]["project_name"] == "Nimbus refunds v2"
    assert client.patch(f"/api/tasks/{t1['id']}", json={"due_date": D(9)}, headers=H).status_code == 403  # change it on the board
    assert client.patch(f"/api/tasks/{t1['id']}", json={"status": "done"}, headers=H).json()["status"] == "done"
    assert get_db().tasks.find_one({"_id": t1["id"]})["board_column"] == "done"
    assert client.patch(f"/api/projects/{pid}", json={"name": "Hacked"}, headers=H).status_code == 403
    assert client.delete(f"/api/projects/{pid}/tasks/{t2['id']}", headers=H).status_code == 403
    # someone outside can't see it; the TL's manager can
    as_(client, "E002", "Ravi12345")
    assert client.get(f"/api/projects/{pid}").status_code == 200  # member
    post(client, "/api/auth/logout")
    assert post(client, "/api/auth/login", {"identifier": "E099", "password": "x"}).status_code in (401, 403)
    as_(client, "M001", "Meera1234")
    full = client.get(f"/api/projects/{pid}").json()
    assert not full["can_manage"] and full["health"]["progress"] == 50
    assert full["milestones"][0]["tasks_done"] == 1


def test_health_flags_jira_link_and_report(client, org, monkeypatch):
    ids = people(client, org)
    as_(client, "T001", "Arjun1234")
    pid = post(client, "/api/projects", {"name": "Payments", "member_ids": [ids["e1"]], "jira_project_key": "COM", "end_date": D(20)}).json()["id"]
    post(client, f"/api/projects/{pid}/milestones", {"name": "Code freeze", "due_date": D(-1)})
    post(client, f"/api/projects/{pid}/tasks", {"title": "Late thing", "assignee_id": ids["e1"], "due_date": D(-2)})
    post(client, f"/api/projects/{pid}/tasks", {"title": "Nobody's", "column": "in_progress"})
    # Jira issues of project COM show on the board
    f = FakeJira()
    f.pages = [[issue("COM-60", "Refund webhook", "indeterminate", DIVYA), issue("COM-61", "Docs", "done", DIVYA)]]
    monkeypatch.setattr(jira, "transport", httpx.MockTransport(f))
    jira.sync()
    full = client.get(f"/api/projects/{pid}").json()
    assert {i["key"]: i["column"] for i in full["jira_issues"]} == {"COM-60": "in_progress", "COM-61": "done"}
    h = full["health"]
    texts = " | ".join(x["text"] for x in h["flags"])
    assert h["level"] == "red" and "Code freeze" in texts and "1 overdue" in texts and "no one assigned" in texts
    assert h["progress"] == 25  # 1 of 4 (2 tasks + 2 Jira issues)
    # milestone reminder goes to the owner once
    assert followups.run_once()["milestones"] == 1 and followups.run_once()["milestones"] == 0
    seen = {}

    def fake(req):
        seen["prompt"] = json.loads(req.content)["contents"][0]["parts"][0]["text"]
        ans = {"headline": "Code freeze slipped; refunds webhook still in progress.", "status": "off_track", "done": ["Docs (COM-61)"],
               "next": ["Finish COM-60"], "risks": ["Late thing is 2 days overdue"], "asks": ["Assign 'Nobody's'"]}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(ans)}]}}]})
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(fake))
    rep = post(client, f"/api/projects/{pid}/report").json()
    assert rep["status"] == "off_track" and "Code freeze" in seen["prompt"] and "COM-60" in seen["prompt"]
    assert client.get(f"/api/projects/{pid}").json()["reports"][0]["headline"].startswith("Code freeze")
    assert client.get("/api/dashboard").json()["projects"][0]["health"]["level"] == "red"
