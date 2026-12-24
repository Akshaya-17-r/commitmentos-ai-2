"""Phase 5: delegation, follow-ups and notifications. MongoDB is mongomock; Gemini is faked."""
import json
from datetime import date, datetime, timedelta, timezone

import httpx

from app import ai, followups
from app.db import get_db

from .conftest import H, post
from .test_phase1 import first_login

TODAY = date.today()
D = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731


def as_(c, ident, pw):
    post(c, "/api/auth/logout")
    assert post(c, "/api/auth/login", {"identifier": ident, "password": pw}).status_code == 200


def setup_people(c, org):
    ids, temps = org
    for key, ident, pw in (("tl", "T001", "Arjun1234"), ("e1", "E001", "Divya1234"), ("e2", "E002", "Ravi12345"), ("mgr", "M001", "Meera1234")):
        post(c, "/api/auth/logout")
        first_login(c, ident, temps[key], pw)
    return ids


def test_assign_update_and_permissions(client, org):
    ids = setup_people(client, org)
    as_(client, "T001", "Arjun1234")
    people = {p["name"]: p for p in client.get("/api/delegation/people").json()["items"]}
    assert set(people) == {"Divya Dev", "Ravi Dev"}  # only her own team
    r = post(client, "/api/delegation", {"assignee_id": ids["other"], "title": "Not mine"})
    assert r.status_code == 404
    t = post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": "Fix payment retry bug", "details": "See PR 482",
                                         "due_date": D(2), "priority": "high"}).json()["task"]
    assert t["assignee_name"] == "Divya Dev" and t["assigned_by_name"] == "Arjun Lead"
    # employees can't delegate
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/delegation", {"assignee_id": ids["e2"], "title": "x y"}).status_code == 403
    n = client.get("/api/notifications").json()
    assert n["unread"] == 1 and "Fix payment retry bug" in n["items"][0]["title"]
    mine = client.get("/api/tasks").json()["items"]
    assert mine[0]["assigned_by_name"] == "Arjun Lead"
    # the assignee can update status, not the task itself, and can't delete it
    assert client.patch(f"/api/tasks/{t['id']}", json={"due_date": D(9)}, headers=H).status_code == 403
    assert client.delete(f"/api/tasks/{t['id']}", headers=H).status_code == 403
    assert client.patch(f"/api/tasks/{t['id']}", json={"status": "blocked"}, headers=H).status_code == 422
    r = client.patch(f"/api/tasks/{t['id']}", json={"status": "blocked", "note": "Waiting for staging access"}, headers=H).json()
    assert r["status"] == "blocked" and r["updates"][-1]["text"] == "Waiting for staging access"
    assert post(client, "/api/notifications/read", {}).json()["ok"]
    # the TL hears about it and sees it at the top
    as_(client, "T001", "Arjun1234")
    n = client.get("/api/notifications").json()
    assert "is blocked on" in n["items"][0]["title"] and n["items"][0]["body"] == "Waiting for staging access"
    d = client.get("/api/delegation").json()
    assert d["summary"]["blocked"] == 1 and d["items"][0]["status"] == "blocked"
    # nudge once, not twice in 12 hours
    assert post(client, f"/api/delegation/{t['id']}/nudge").status_code == 200
    assert post(client, f"/api/delegation/{t['id']}/nudge").status_code == 429
    # move it to Ravi
    r = client.patch(f"/api/delegation/{t['id']}", json={"assignee_id": ids["e2"], "note": "Ravi has staging access"}, headers=H).json()["task"]
    assert r["assignee_name"] == "Ravi Dev" and r["status"] == "open"
    as_(client, "E002", "Ravi12345")
    assert client.get("/api/tasks").json()["items"][0]["title"] == "Fix payment retry bug"
    client.patch(f"/api/tasks/{t['id']}", json={"status": "done", "note": "Merged"}, headers=H)
    as_(client, "T001", "Arjun1234")
    assert client.get("/api/delegation").json()["summary"]["done_7d"] == 1
    # the manager can assign to the TL and the TL's team, but not see the TL's delegation list
    as_(client, "M001", "Meera1234")
    names = {p["name"] for p in client.get("/api/delegation/people").json()["items"]}
    assert names == {"Arjun Lead", "Divya Dev", "Ravi Dev"}
    assert client.get("/api/delegation").json()["items"] == []


def test_assigning_during_leave_asks_first(client, org):
    ids = setup_people(client, org)
    as_(client, "E001", "Divya1234")
    mon = TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 + 7)
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": mon.isoformat(), "end_date": (mon + timedelta(days=1)).isoformat(), "reason": "Trip"}).json()
    as_(client, "T001", "Arjun1234")
    assert "asked for casual leave" in client.get("/api/notifications").json()["items"][0]["title"]
    post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True})
    r = post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": "Deploy hotfix", "due_date": mon.isoformat()}).json()
    assert r["needs_confirm"] and "on leave" in r["message"]
    assert get_db().tasks.count_documents({}) == 0
    r = post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": "Deploy hotfix", "due_date": mon.isoformat(), "force": True})
    assert r.status_code == 201
    as_(client, "E001", "Divya1234")
    titles = [n["title"] for n in client.get("/api/notifications").json()["items"]]
    assert any("approved your casual leave" in x for x in titles)


def test_follow_ups_run_once_each(client, org):
    ids = setup_people(client, org)
    as_(client, "T001", "Arjun1234")
    soon = post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": "Write release notes", "due_date": D(1)}).json()["task"]
    late = post(client, "/api/delegation", {"assignee_id": ids["e2"], "title": "Update runbook", "due_date": D(0)}).json()["task"]
    db = get_db()
    db.tasks.update_one({"_id": late["id"]}, {"$set": {"due_date": D(-2), "last_update_at": datetime.now(timezone.utc) - timedelta(days=4)}})
    r = followups.run_once()
    assert r["due_soon"] == 1 and r["overdue"] == 1 and r["quiet"] == 1
    assert followups.run_once() == {"due_soon": 0, "due_today": 0, "overdue": 0, "quiet": 0, "leave_waiting": 0, "milestones": 0}
    titles = [n["title"] for n in db.notifications.find({"user_id": ids["tl"]})]
    assert any("2 days overdue" in t for t in titles)
    as_(client, "T001", "Arjun1234")
    dash = client.get("/api/dashboard").json()
    assert dash["delegation"]["overdue"] == 1 and dash["delegation"]["open"] == 2
    as_(client, "E001", "Divya1234")
    assert client.get("/api/dashboard").json()["assigned_to_me"] == {"open": 1, "overdue": 0}
    assert soon["id"]


def test_overload_flag_and_ai_summary(client, org, monkeypatch):
    ids = setup_people(client, org)
    as_(client, "T001", "Arjun1234")
    for i in range(7):
        post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": f"Ticket {i}"})
    post(client, "/api/delegation", {"assignee_id": ids["e2"], "title": "One thing"})
    people = {p["name"]: p for p in client.get("/api/delegation/people").json()["items"]}
    assert people["Divya Dev"]["overloaded"] and not people["Ravi Dev"]["overloaded"]
    assert client.get("/api/dashboard").json()["delegation"]["overloaded"][0]["name"] == "Divya Dev"
    seen = {}

    def fake(req):
        seen["prompt"] = json.loads(req.content)["contents"][0]["parts"][0]["text"]
        ans = {"headline": "Divya has 7 open tickets.", "points": ["Ravi has one task."], "suggestions": ["Move two tickets to Ravi."]}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(ans)}]}}]})
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(fake))
    s = post(client, "/api/delegation/summary").json()
    assert s["suggestions"] == ["Move two tickets to Ravi."] and "Ticket 6" in seen["prompt"]
