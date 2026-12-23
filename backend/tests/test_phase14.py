"""Phase 14: timesheets and effort."""
from datetime import date, timedelta

import httpx

from app import planning, slack
from app.config import get_settings
from app.db import get_db

from .conftest import H, post
from .test_phase10 import as_, people

T = date.today()
WEEK = T - timedelta(days=T.weekday())  # this Monday
LAST = WEEK - timedelta(days=7)


def _day(i: int) -> str:
    return (LAST + timedelta(days=i)).isoformat()


def test_log_rules_and_weekly_sheet(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    tid = post(client, "/api/tasks", {"title": "Refund API", "estimate_hours": 10}).json()["id"]
    other_task = get_db().tasks.find_one({"user_id": {"$ne": ids["e1"]}})
    assert post(client, "/api/timesheets/entries", {"date": (T + timedelta(days=1)).isoformat(), "hours": 2, "task_id": tid}).status_code == 422  # future
    assert post(client, "/api/timesheets/entries", {"date": (T - timedelta(days=90)).isoformat(), "hours": 2}).status_code == 422  # too old
    if other_task:
        assert post(client, "/api/timesheets/entries", {"date": _day(0), "hours": 2, "task_id": other_task["_id"]}).status_code == 422
    assert post(client, "/api/timesheets/entries", {"date": _day(0), "hours": 25}).status_code == 422
    e = post(client, "/api/timesheets/entries", {"date": _day(0), "hours": 3.1, "task_id": tid, "note": "design"}).json()
    assert e["hours"] == 3.0 and e["label"] == "Refund API"  # rounded to the quarter hour
    assert post(client, "/api/timesheets/entries", {"date": _day(0), "hours": 22}).status_code == 422  # day over 24 h
    # the grid replaces the week as typed
    grid = {"start": LAST.isoformat(), "rows": [{"task_id": tid, "hours": {_day(0): 4, _day(1): 6}}, {"label": "Team meeting", "hours": {_day(2): 1.5}}]}
    v = client.put("/api/timesheets/week", json=grid, headers=H).json()
    assert v["total"] == 11.5 and v["per_day"][_day(1)] == 6 and {r["label"] for r in v["rows"]} == {"Refund API", "Team meeting"}
    assert get_db().tasks.find_one({"_id": tid})["logged_hours"] == 10
    assert v["expected"][_day(5)] == 0 and v["expected"][_day(0)] == planning.hours_per_day()  # Saturday expects nothing
    # logged time feeds the planner: 10 h estimate, 10 h logged, still open -> a little is left, not 10 h
    assert planning.remaining_hours(get_db().tasks.find_one({"_id": tid})) == 0.5
    mine = {t["id"]: t for t in client.get("/api/tasks").json()["items"]}
    assert mine[tid]["logged_hours"] == 10


def test_submit_approve_lock_and_send_back(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/timesheets/submit", {"start": LAST.isoformat()}).status_code == 422  # nothing logged
    client.put("/api/timesheets/week", json={"start": LAST.isoformat(), "rows": [{"label": "Support", "hours": {_day(0): 8, _day(1): 4}}]}, headers=H)
    r = post(client, "/api/timesheets/submit", {"start": LAST.isoformat()}).json()
    assert r["status"] == "submitted" and _day(1) in r["short_days"]  # 4 h on a working day is flagged, not blocked
    assert post(client, "/api/timesheets/entries", {"date": _day(2), "hours": 1}).status_code == 409  # locked
    assert post(client, "/api/timesheets/submit", {"start": (WEEK + timedelta(days=7)).isoformat()}).status_code == 422  # future week
    sid = f"{ids['e1']}:{LAST.isoformat()}"
    as_(client, "E002", "Ravi12345")
    assert post(client, f"/api/timesheets/{sid}/decide", {"approve": True}).status_code == 404  # not their approver
    as_(client, "T001", "Arjun1234")
    ap = client.get("/api/timesheets/approvals").json()
    assert [p["name"] for p in ap["pending"]] == ["Divya Dev"] and "Ravi Dev" in [m["name"] for m in ap["missing_last_week"]]
    assert client.get(f"/api/timesheets/week?start={LAST.isoformat()}&user_id={ids['e1']}").json()["can_decide"]
    assert client.get(f"/api/timesheets/week?user_id={ids['other']}").status_code == 404
    assert post(client, f"/api/timesheets/{sid}/decide", {"approve": False}).status_code == 422  # needs a reason
    assert post(client, f"/api/timesheets/{sid}/decide", {"approve": False, "note": "Tuesday looks short"}).json()["status"] == "rejected"
    as_(client, "E001", "Divya1234")
    v = client.get(f"/api/timesheets/week?start={LAST.isoformat()}").json()
    assert v["status"] == "rejected" and v["editable"] and v["note"] == "Tuesday looks short"
    post(client, "/api/timesheets/entries", {"date": _day(1), "hours": 4, "label": "Support"})
    assert client.get(f"/api/timesheets/week?start={LAST.isoformat()}").json()["status"] == "draft"  # editing reopens it
    post(client, "/api/timesheets/submit", {"start": LAST.isoformat()})
    as_(client, "T001", "Arjun1234")
    assert post(client, f"/api/timesheets/{sid}/decide", {"approve": True}).json()["status"] == "approved"
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/timesheets/withdraw", {"start": LAST.isoformat()}).status_code == 409
    assert any("approved your timesheet" in n["title"] for n in client.get("/api/notifications").json()["items"])


def test_approve_from_slack_button(client, org, monkeypatch):
    ids = people(client, org)
    s = get_settings()
    monkeypatch.setattr(s, "slack_bot_token", "xoxb-test")
    monkeypatch.setattr(slack, "sync_mode", True)
    posts, replies = [], []

    def fake(req):
        if req.url.host == "hooks.slack.com":
            import json as j
            replies.append(j.loads(req.content))
            return httpx.Response(200)
        m = req.url.path.rsplit("/", 1)[-1]
        if m == "users.lookupByEmail":
            return httpx.Response(200, json={"ok": True, "user": {"id": "UARJUN" if "arjun" in req.content.decode() else "UX"}})
        if m == "users.info":
            return httpx.Response(200, json={"ok": True, "user": {"profile": {"email": "arjun@corp.example.com"}}})
        if m == "chat.postMessage":
            import json as j
            posts.append(j.loads(req.content))
        return httpx.Response(200, json={"ok": True})
    monkeypatch.setattr(slack, "transport", httpx.MockTransport(fake))
    as_(client, "E001", "Divya1234")
    client.put("/api/timesheets/week", json={"start": LAST.isoformat(), "rows": [{"label": "Support", "hours": {_day(0): 8}}]}, headers=H)
    post(client, "/api/timesheets/submit", {"start": LAST.isoformat()})
    dm = next(p for p in posts if p["channel"] == "UARJUN")
    btn = next(e["action_id"] for b in dm["blocks"] if b["type"] == "actions" for e in b["elements"] if e["action_id"].startswith("cos_ts_approve"))
    slack.handle({"type": "interactive", "payload": {"type": "block_actions", "user": {"id": "UARJUN"}, "response_url": "https://hooks.slack.com/x", "actions": [{"action_id": btn}]}})
    assert get_db().timesheets.find_one({"_id": f"{ids['e1']}:{LAST.isoformat()}"})["status"] == "approved"
    assert replies[-1]["text"].startswith("Approved: Divya Dev")


def test_planned_vs_actual(client, org):
    ids = people(client, org)
    as_(client, "T001", "Arjun1234")
    pid = post(client, "/api/projects", {"name": "Refunds", "member_ids": [ids["e1"]]}).json()["id"]
    t1 = post(client, f"/api/projects/{pid}/tasks", {"title": "API", "assignee_id": ids["e1"], "estimate_hours": 8}).json()["id"]
    post(client, f"/api/projects/{pid}/tasks", {"title": "Docs", "assignee_id": ids["e1"], "estimate_hours": 4})
    as_(client, "E001", "Divya1234")
    client.put("/api/timesheets/week", json={"start": LAST.isoformat(), "rows": [{"task_id": t1, "hours": {_day(0): 6, _day(1): 6}},
                                                                                {"project_id": pid, "hours": {_day(2): 2}}]}, headers=H)
    client.patch(f"/api/tasks/{t1}", json={"status": "done"}, headers=H)
    me = client.get("/api/timesheets/effort").json()
    assert [p["name"] for p in me["people"]] == ["Divya Dev"]  # employees see only themselves
    assert me["people"][0]["logged_h"] == 14 and me["people"][0]["actual_over_estimate"] == 1.5
    assert me["tasks"][0] == {"title": "API", "owner": "Divya Dev", "estimate_h": 8, "actual_h": 12, "ratio": 1.5}
    pr = next(p for p in me["projects"] if p["id"] == pid)
    assert pr["planned_h"] == 12 and pr["logged_h"] == 14
    as_(client, "T001", "Arjun1234")
    team = client.get("/api/timesheets/effort").json()
    assert {"Divya Dev", "Ravi Dev", "Arjun Lead"} <= {p["name"] for p in team["people"]}
