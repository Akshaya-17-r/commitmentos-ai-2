"""Phase 3: Google Calendar two-way link, leave with approval, holidays.

Google is NOT called: its replies are faked (FakeGoogle). MongoDB is mongomock.
"""
from datetime import date, timedelta

import pytest

from app import google
from app.db import get_db

from .conftest import H, post
from .test_phase1 import first_login
from .test_phase2 import connect, fakes  # noqa: F401  (fixture)

TODAY = date.today()
MON = TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 + 7)  # a Monday 1-2 weeks ahead
D = lambda n: (MON + timedelta(days=n)).isoformat()  # noqa: E731


@pytest.fixture()
def people(client, org):
    ids, temps = org
    return ids, temps


def login(c, ident, temp, new):
    post(c, "/api/auth/logout")
    first_login(c, ident, temp, new)


def relogin(c, ident, pw):
    post(c, "/api/auth/logout")
    assert post(c, "/api/auth/login", {"identifier": ident, "password": pw}).status_code == 200


def gcal_event(eid, title, day, start=None, end=None, **extra):
    if start:
        ev = {"start": {"dateTime": f"{day}T{start}:00+05:30"}, "end": {"dateTime": f"{day}T{end}:00+05:30"}}
    else:
        nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        ev = {"start": {"date": day}, "end": {"date": nxt}}
    return {"id": eid, "summary": title, "status": "confirmed", "htmlLink": f"https://calendar.google.com/{eid}", **ev, **extra}


def test_calendar_only_access_and_reading_events(client, people, fakes):
    g, _ = fakes
    ids, temps = people
    login(client, "E001", temps["e1"], "Divya1234")
    g.scope = google.CALENDAR_SCOPE  # the person unticked Gmail on Google's screen
    g.events = {
        "a": gcal_event("a", "Standup", D(0), "10:00", "10:15"),
        "b": gcal_event("b", "Offsite", D(2)),
        "c": gcal_event("c", "Declined sync", D(0), "15:00", "16:00", attendees=[{"self": True, "responseStatus": "declined"}]),
        "d": gcal_event("d", "Gone", D(0), "17:00", "18:00", status="cancelled"),
    }
    assert "calendar=1&mail=0" in connect(client)
    s = client.get("/api/gmail/status").json()
    assert s["google_connected"] and s["calendar_connected"] and not s["connected"]
    assert get_db().emails.count_documents({}) == 0  # Gmail not read without permission
    cal = client.get(f"/api/calendar?start={D(0)}&end={D(6)}").json()
    assert cal["google"]["connected"]
    titles = {e["title"]: e for e in cal["events"]}
    assert set(titles) == {"Standup", "Offsite"}
    assert titles["Standup"]["start_time"] == "10:00" and titles["Offsite"]["all_day"] and titles["Offsite"]["end_date"] == D(2)


def test_task_to_google_calendar_never_overbooks(client, people, fakes):
    g, _ = fakes
    ids, temps = people
    login(client, "E001", temps["e1"], "Divya1234")
    g.events = {"a": gcal_event("a", "Design review", D(1), "14:00", "15:00")}
    connect(client)
    t = post(client, "/api/tasks", {"title": "Call vendor", "due_date": D(1), "due_time": "14:30"}).json()
    r = post(client, f"/api/tasks/{t['id']}/calendar", {}).json()
    assert r["added"] is False and r["conflicts"][0]["title"] == "Design review"
    assert len(g.events) == 1  # nothing was added
    r = post(client, f"/api/tasks/{t['id']}/calendar", {"force": True}).json()
    assert r["added"] and r["task"]["in_google_calendar"]
    ev = next(e for e in g.events.values() if e["summary"] == "Call vendor")
    assert ev["extendedProperties"]["private"]["cos_id"] == t["id"] and ev["start"]["timeZone"] == "Asia/Kolkata"
    # after a re-read, the app's own event is not shown twice
    post(client, "/api/calendar/sync")
    cal = client.get(f"/api/calendar?start={D(0)}&end={D(6)}").json()
    assert [e["title"] for e in cal["events"]] == ["Design review"]
    # moving, finishing and deleting the task keeps Google in step
    client.patch(f"/api/tasks/{t['id']}", json={"due_date": D(3), "due_time": "09:00"}, headers=H)
    assert ev["start"]["dateTime"].startswith(f"{D(3)}T09:00")
    client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}, headers=H)
    assert ev["summary"] == "✓ Call vendor"
    client.delete(f"/api/tasks/{t['id']}", headers=H)
    assert all(e["summary"] != "✓ Call vendor" for e in g.events.values())


def test_auto_add_setting(client, people, fakes):
    g, _ = fakes
    ids, temps = people
    login(client, "E001", temps["e1"], "Divya1234")
    connect(client)
    before = len(g.events)  # tasks from email are not added while the setting is off
    assert post(client, "/api/calendar/settings", {"push_tasks": True}).json()["push_tasks"]
    t = post(client, "/api/tasks", {"title": "Submit expenses", "due_date": D(4)}).json()
    assert t["in_google_calendar"] and len(g.events) == before + 1
    ev = g.events[f"ev{g.n}"]
    assert ev["start"] == {"date": D(4)} and ev["end"] == {"date": D(5)}


def test_leave_flow(client, people, fakes):
    g, _ = fakes
    ids, temps = people
    # HR adds a holiday on Wednesday
    assert post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"}).status_code == 200
    assert post(client, "/api/holidays", {"date": D(2), "name": "Founders' Day"}).status_code == 201
    assert post(client, "/api/holidays", {"date": D(2), "name": "Again"}).status_code == 409
    # Divya applies for Mon-Fri: 4 working days because of the holiday
    login(client, "E001", temps["e1"], "Divya1234")
    connect(client)
    assert post(client, "/api/holidays", {"date": D(3), "name": "Nope"}).status_code == 403
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": D(0), "end_date": D(4), "reason": "Family function"}).json()
    assert lv["days"] == 4 and lv["status"] == "pending" and lv["approver_name"] == "Arjun Lead"
    assert post(client, "/api/leaves", {"type": "sick", "start_date": D(4), "end_date": D(4), "reason": "x x"}).status_code == 409
    assert post(client, "/api/leaves", {"type": "casual", "start_date": D(5), "end_date": D(6), "reason": "weekend"}).status_code == 422
    # Ravi (same team) can't decide, and doesn't see pending leave or the reason
    login(client, "E002", temps["e2"], "Ravi12345")
    assert post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True}).status_code == 404
    assert client.get("/api/leaves?view=team").json()["items"] == []
    # Team Lead sees it to approve; declining needs a reason
    login(client, "T001", temps["tl"], "Arjun1234")
    pending = client.get("/api/leaves?view=approvals").json()["items"]
    assert [p["id"] for p in pending] == [lv["id"]] and pending[0]["reason"] == "Family function"
    assert post(client, f"/api/leaves/{lv['id']}/decide", {"approve": False}).status_code == 422
    r = post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True, "note": "Enjoy"}).json()
    assert r["status"] == "approved"
    assert post(client, f"/api/leaves/{lv['id']}/decide", {"approve": False, "note": "no"}).status_code == 409
    # approved leave went to Divya's own Google Calendar as an all-day event
    ev = next(e for e in g.events.values() if e["summary"] == "Casual leave")
    assert ev["start"] == {"date": D(0)} and ev["end"] == {"date": D(5)}
    # Ravi now sees she's away, without the reason
    relogin(client, "E002", "Ravi12345")
    team = client.get("/api/leaves?view=team").json()["items"]
    assert team[0]["name"] == "Divya Dev" and team[0]["reason"] is None
    cal = client.get(f"/api/calendar?start={D(0)}&end={D(6)}").json()
    assert cal["leaves"][0]["name"] == "Divya Dev" and cal["holidays"][0]["name"] == "Founders' Day"
    # Divya cancels: the Google event goes too
    relogin(client, "E001", "Divya1234")
    assert post(client, f"/api/leaves/{lv['id']}/cancel").status_code == 200
    assert all(e["summary"] != "Casual leave" for e in g.events.values())
    mine = client.get("/api/leaves").json()
    assert mine["items"][0]["status"] == "cancelled" and mine["approver"] == "Arjun Lead"


def test_team_lead_leave_goes_to_manager_and_dashboard(client, people):
    ids, temps = people
    login(client, "T001", temps["tl"], "Arjun1234")
    lv = post(client, "/api/leaves", {"type": "earned", "start_date": D(0), "end_date": D(1), "reason": "Trip home"}).json()
    assert lv["approver_name"] == "Meera Manager"
    assert client.get("/api/leaves?view=approvals").json()["items"] == []  # can't approve own leave
    login(client, "M001", temps["mgr"], "Meera1234")
    assert client.get("/api/dashboard").json()["pending_approvals"] == 1
    post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True})
    login(client, "E001", temps["e1"], "Divya1234")
    d = client.get("/api/dashboard").json()
    assert d["my_leave"] == [] and d["pending_approvals"] == 0
    # away list covers the next 7 days only
    assert all(a["name"] == "Arjun Lead" for a in d["away"])


def test_hr_alone_can_approve_own_leave(client):
    post(client, "/api/auth/setup", {"employee_id": "HR1", "name": "Solo HR", "email": "solo@example.com", "password": "Strong123"})
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": D(0), "end_date": D(0), "half_day": True, "reason": "Errand"}).json()
    assert lv["days"] == 0.5
    assert post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True}).json()["status"] == "approved"
