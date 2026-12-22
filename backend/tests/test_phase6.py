"""Phase 6: meeting scheduler. Google is faked; MongoDB is mongomock."""
import json
from datetime import date, timedelta

from app.db import get_db

from .conftest import post
from .test_phase1 import first_login
from .test_phase2 import connect, fakes  # noqa: F401  (fixture)
from .test_phase3 import gcal_event

TODAY = date.today()
MON = TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 + 7)
D = lambda n: (MON + timedelta(days=n)).isoformat()  # noqa: E731


def as_(c, ident, pw):
    post(c, "/api/auth/logout")
    assert post(c, "/api/auth/login", {"identifier": ident, "password": pw}).status_code == 200


def people(client, org):
    ids, temps = org
    for key, ident, pw in (("tl", "T001", "Arjun1234"), ("e1", "E001", "Divya1234"), ("e2", "E002", "Ravi12345")):
        post(client, "/api/auth/logout")
        first_login(client, ident, temps[key], pw)
    return ids


def test_suggest_uses_free_busy_only(client, org, fakes):
    g, _ = fakes
    ids = people(client, org)
    # Divya connects her calendar: busy Monday 09:30-12:00 ("Secret 1:1") and on leave Tuesday
    as_(client, "E001", "Divya1234")
    g.events = {"a": gcal_event("a", "Secret 1:1 about salary", D(0), "09:30", "12:00")}
    connect(client)
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": D(1), "end_date": D(1), "reason": "x x"}).json()
    as_(client, "T001", "Arjun1234")
    post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True})
    post(client, "/api/auth/logout")
    assert post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"}).status_code == 200
    post(client, "/api/holidays", {"date": D(2), "name": "Founders' Day"})
    # Arjun looks for an hour with Divya (required) and Ravi (optional), Mon-Wed
    as_(client, "T001", "Arjun1234")
    r = post(client, "/api/meetings/suggest", {"required": [ids["e1"]], "optional": [ids["e2"]], "duration": 60, "start": D(0), "end": D(2)})
    assert r.status_code == 200, r.text
    s = r.json()
    assert "Secret" not in json.dumps(s)  # never another person's event title
    assert s["all_free"] and s["holidays"] == [{"date": D(2), "name": "Founders' Day"}]
    first = s["slots"][0]
    assert first["date"] == D(0) and first["start"] >= "12:00"  # Divya busy until noon, on leave Tuesday, Wednesday a holiday
    assert all(sl["date"] == D(0) for sl in s["slots"] if sl["required_busy"] == 0)
    who = {p["id"]: p for p in s["people"]}
    assert who[ids["e1"]]["calendar"] and not who[ids["e2"]]["calendar"]
    states = {p["id"]: p["state"] for p in first["people"]}
    assert states[ids["e1"]] == "free" and states[ids["e2"]] == "unknown"
    # can't invite people outside your circle
    assert post(client, "/api/meetings/suggest", {"required": [ids["other"]], "duration": 30, "start": D(0), "end": D(0)}).status_code == 404


def test_book_rechecks_and_sends_invites(client, org, fakes):
    g, _ = fakes
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    connect(client)
    as_(client, "T001", "Arjun1234")
    connect(client)
    # Divya gets busy at 15:00 after the suggestions were made
    g.events["late"] = gcal_event("late", "Dentist", D(0), "15:00", "16:00")
    body = {"title": "Sprint 25 planning", "agenda": "Backlog and capacity", "required": [ids["e1"]], "optional": [ids["e2"]],
            "date": D(0), "start": "15:00", "duration": 60}
    r = post(client, "/api/meetings", body).json()
    assert r["needs_confirm"] and r["clashes"][0]["name"] in ("Divya Dev", "Arjun Lead")
    assert get_db().meetings.count_documents({}) == 0  # nothing booked without the organizer's OK
    r = post(client, "/api/meetings", {**body, "start": "11:00"})
    assert r.status_code == 201, r.text
    m = r.json()["meeting"]
    assert m["google_invites"] and r.json()["note"] is None
    ev = next(e for e in g.events.values() if e.get("summary") == "Sprint 25 planning")
    assert {a["email"] for a in ev["attendees"]} == {"divya.dev@gmail.example", "ravi@corp.example.com"}
    assert next(a for a in ev["attendees"] if a["email"] == "ravi@corp.example.com")["optional"] is True
    assert ev["conferenceData"]["createRequest"]["conferenceSolutionKey"]["type"] == "hangoutsMeet"
    assert any("sendUpdates=all" in c and "conferenceDataVersion=1" in c for c in g.calls)
    # Ravi is told in the app and answers
    as_(client, "E002", "Ravi12345")
    assert "invited you" in client.get("/api/notifications").json()["items"][0]["title"]
    mine = client.get("/api/meetings").json()["items"]
    assert mine[0]["title"] == "Sprint 25 planning" and mine[0]["my_response"] is None
    assert post(client, f"/api/meetings/{m['id']}/respond", {"response": "maybe"}).status_code == 200
    cal = client.get(f"/api/calendar?start={D(0)}&end={D(0)}").json()
    assert cal["meetings"][0]["response"] == "maybe"
    assert client.delete(f"/api/meetings/{m['id']}", headers={"X-Requested-With": "CommitmentOS"}).status_code == 404  # not his
    # Arjun cancels: the Google event goes, everyone is told
    as_(client, "T001", "Arjun1234")
    assert "might attend" in client.get("/api/notifications").json()["items"][0]["title"]
    r = client.delete(f"/api/meetings/{m['id']}", headers={"X-Requested-With": "CommitmentOS"}).json()
    assert r["ok"] and all(e.get("summary") != "Sprint 25 planning" for e in g.events.values())
    assert client.get("/api/meetings").json()["items"] == []


def test_without_google_meeting_is_in_app_only(client, org):
    ids = people(client, org)
    as_(client, "T001", "Arjun1234")
    r = post(client, "/api/meetings", {"title": "1:1", "required": [ids["e2"]], "date": D(0), "start": "10:00", "duration": 30})
    assert r.status_code == 201 and "Connect Google Calendar" in r.json()["note"]
    # the booked meeting now blocks Ravi's time: a second booking at 10:00 asks first, and searches skip it
    r = post(client, "/api/meetings", {"title": "Clash", "required": [ids["e2"]], "date": D(0), "start": "10:15", "duration": 30}).json()
    assert r["needs_confirm"] and {c["name"] for c in r["clashes"]} == {"Ravi Dev", "Arjun Lead"}
    s = post(client, "/api/meetings/suggest", {"required": [ids["e2"]], "duration": 30, "start": D(0), "end": D(0)}).json()
    assert all(not ("09:45" < sl["start"] < "10:30") for sl in s["slots"] if sl["required_busy"] == 0)
    assert post(client, "/api/meetings", {"title": "Past", "required": [ids["e2"]], "date": (TODAY - timedelta(days=1)).isoformat(),
                                          "start": "10:00", "duration": 30}).status_code == 422
