"""Phase 11: the paper's planning core. Formulas checked by hand; flows on mongomock with no outside services."""
import math
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app import planning
from app.db import get_db

from .conftest import H, post
from .test_phase10 import as_, people

T = date.today()
MON = T + timedelta(days=(7 - T.weekday()) % 7 or 7)  # next Monday, so dates fall on working days


# ---------------------------------------------------------------- formulas (paper Eq. 2-6)

def test_formulas_match_the_paper():
    assert planning.reliability(0, 0) == 0.8  # Eq. 5: a newcomer starts at 0.8
    assert planning.reliability(10, 10) == 14 / 15 and planning.reliability(0, 5) == 0.4
    assert planning.capacity(8, 5, 16) == 24  # Eq. 2
    assert planning.load(18, 6, 24) == 1.0 and planning.load(1, 0, 0) == math.inf and planning.load(0, 0, 0) == 0  # Eq. 3
    assert planning.spare(1.7) == 0 and planning.spare(0.25) == 0.75
    assert planning.availability(24, 6, 8, 5) == 18 / 40
    assert planning.WEIGHTS["tuned"] == (0.40, 0.10, 0.50, 0.00) and planning.WEIGHTS["default"] == (0.40, 0.25, 0.25, 0.10)
    assert math.isclose(planning.score(0.9, 0.5, 0.6, 0.8, planning.WEIGHTS["default"]), 0.4 * 0.9 + 0.25 * 0.5 + 0.25 * 0.6 + 0.1 * 0.8)  # Eq. 4
    pairs = [("2026-01-10", "2026-01-09"), ("2026-01-10", "2026-01-13"), ("2026-01-10", "2026-01-10"), ("2026-01-10", "2026-01-11")]
    assert planning.miss_rate(pairs) == 0.5 and planning.mean_lateness(pairs) == 1.0 and planning.miss_rate([]) is None  # Eq. 6
    assert planning.coeff_variation([1, 1, 1]) == 0 and round(planning.coeff_variation([0.5, 1.5]), 3) == 0.5


def test_handover_selection_is_algorithm_1():
    leave_end = date(2026, 3, 6)
    items = [{"id": "a", "hours": 4, "due": date(2026, 3, 2)}, {"id": "b", "hours": 4, "due": date(2026, 3, 3)},
             {"id": "c", "hours": 4, "due": date(2026, 3, 20)}, {"id": "d", "hours": 4, "due": date(2026, 3, 8)}]
    # 6 free hours: a fits, b doesn't (due during leave), c is due long after return, d is due 2 days after return
    assert [c["id"] for c in planning.handover_candidates(6, items, leave_end)] == ["b", "d"]


def test_planner_two_passes_daily_cap_and_no_overlap():
    z = ZoneInfo("Asia/Kolkata")
    d0 = date(2026, 3, 2)
    days = [d0 + timedelta(days=i) for i in range(3)]
    free = [planning.Interval(datetime.combine(d, time(9, 30), z), datetime.combine(d, time(18, 30), z)) for d in days]
    lunch = [planning.Interval(datetime.combine(d, time(13), z), datetime.combine(d, time(14), z)) for d in days]
    meeting = [planning.Interval(datetime.combine(d0, time(10), z), datetime.combine(d0, time(11), z))]
    free = planning.subtract(free, lunch + meeting)
    dl = lambda d: datetime.combine(d, time(18, 30), z)  # noqa: E731
    tasks = [planning.PlanTask("impossible", 30, dl(d0)), planning.PlanTask("a", 5, dl(d0)), planning.PlanTask("b", 6, dl(days[1])),
             planning.PlanTask("c", 3, dl(days[2]))]
    res = planning.schedule(tasks, free, now=datetime.combine(d0, time(9), z), daily_cap_h=6, tz=z)
    # the impossible task doesn't push feasible ones out: a, b, c are not at risk
    assert res.at_risk == ["impossible"] and "impossible" in res.unscheduled_hours
    blocks = sorted(res.blocks, key=lambda b: b.start)
    for x, y in zip(blocks, blocks[1:]):
        assert x.end <= y.start  # no overlap between blocks
    for b in blocks:
        assert not any(b.start < i.end and b.end > i.start for i in lunch + meeting)  # never over lunch or the meeting
    per_day: dict = {}
    for b in blocks:
        per_day[b.start.date()] = per_day.get(b.start.date(), 0) + (b.end - b.start).total_seconds() / 3600
    assert all(h <= 6 + 1e-9 for h in per_day.values())  # daily cap
    for tid in "abc":
        mine = [b for b in blocks if b.task_id == tid]
        assert sum((b.end - b.start).total_seconds() for b in mine) / 3600 == {"a": 5, "b": 6, "c": 3}[tid]
        assert max(b.end for b in mine) <= dl({"a": d0, "b": days[1], "c": days[2]}[tid])


# ---------------------------------------------------------------- flows

def _task(uid, title, due, hours, status="open", **kw):
    now = datetime.now(timezone.utc)
    doc = {"_id": uuid.uuid4().hex, "user_id": uid, "title": title, "details": "", "kind": "task", "priority": "medium", "due_date": due,
           "due_time": None, "status": status, "source": "manual", "created_at": now, "updated_at": now, "completed_at": None,
           "estimate_hours": hours, **kw}
    get_db().tasks.insert_one(doc)
    return doc


def test_recommend_explains_the_four_terms(client, org):
    ids = people(client, org)
    as_(client, "E001", "Divya1234")
    assert client.put(f"/api/planning/skills/{ids['e2']}", json={"skills": {"python": 0.9}}, headers=H).status_code == 403  # employees can't
    as_(client, "T001", "Arjun1234")
    assert client.put(f"/api/planning/skills/{ids['other']}", json={"skills": {"python": 1}}, headers=H).status_code == 404  # not theirs
    assert client.put(f"/api/planning/skills/{ids['e1']}", json={"skills": {"Python": 1.5}}, headers=H).status_code == 422
    assert client.put(f"/api/planning/skills/{ids['e1']}", json={"skills": {"Python": 0.9, "SQL": 0.5}}, headers=H).json()["skills"]["python"] == 0.9
    client.put(f"/api/planning/skills/{ids['e2']}", json={"skills": {"python": 0.3}}, headers=H)
    due = (MON + timedelta(days=4)).isoformat()
    r = post(client, "/api/planning/recommend", {"skill": "python", "due_date": due, "estimate_hours": 4}).json()
    assert [x["name"] for x in r["items"]] == ["Divya Dev", "Ravi Dev"]  # both free, Divya is stronger at python
    top = r["items"][0]
    assert top["K"] == 0.9 and top["P"] == 0.8 and top["C"] == 1.0 and top["fits"]
    assert math.isclose(top["score"], round(0.4 * 0.9 + 0.1 * top["A"] + 0.5 * 1.0, 3), abs_tol=1e-3)
    # Divya is now buried in work: spare capacity C falls to 0 and Ravi comes first
    for i in range(4):
        _task(ids["e1"], f"Big job {i}", due, 20)
    r = post(client, "/api/planning/recommend", {"skill": "python", "due_date": due}).json()
    assert r["items"][0]["name"] == "Ravi Dev" and r["items"][1]["C"] == 0 and r["items"][1]["load"] > 1
    assert "booked" in r["items"][1]["why"]
    team = client.get("/api/planning/team?days=10").json()
    assert team["items"][0]["name"] == "Divya Dev" and team["items"][0]["overloaded"]
    assert team["measures"]["overload_share"] == 0.5 and team["weights"] == {"K": 0.4, "A": 0.1, "C": 0.5, "P": 0.0}


def test_leave_handover_waits_for_approval(client, org):
    ids = people(client, org)
    leave_start, leave_end = MON + timedelta(days=1), MON + timedelta(days=3)
    t_ok = _task(ids["e1"], "Small fix", (MON + timedelta(days=10)).isoformat(), 1)
    t_big = _task(ids["e1"], "Refund API", (MON + timedelta(days=2)).isoformat(), 60)
    t_late = _task(ids["e1"], "Docs update", (leave_end + timedelta(days=1)).isoformat(), 4)
    t_jira = _task(ids["e1"], "COM-41: Fix retries", (leave_end + timedelta(days=2)).isoformat(), 4, source="jira", jira_key="COM-41",
                   jira_url="https://x.atlassian.net/browse/COM-41")
    as_(client, "E001", "Divya1234")
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": leave_start.isoformat(), "end_date": leave_end.isoformat(), "reason": "Family function"}).json()
    as_(client, "T001", "Arjun1234")
    assert post(client, f"/api/leaves/{lv['id']}/decide", {"approve": True}).status_code == 200
    hs = client.get("/api/planning/handovers").json()["to_decide"]
    titles = {h["task_title"]: h for h in hs}
    assert set(titles) == {"Refund API", "Docs update", "COM-41: Fix retries"}  # Small fix is due long after she's back
    assert all(h["to_name"] == "Ravi Dev" for h in hs)
    assert get_db().tasks.find_one({"_id": t_big["_id"]})["user_id"] == ids["e1"]  # nothing moved yet
    assert any("may need someone else" in n["title"] for n in client.get("/api/notifications").json()["items"])
    # approve one, keep one, Jira one is changed in Jira
    r = post(client, f"/api/planning/handovers/{titles['Refund API']['id']}", {"approve": True}).json()
    assert r["handover"]["status"] == "approved"
    moved = get_db().tasks.find_one({"_id": t_big["_id"]})
    assert moved["user_id"] == ids["e2"] and moved["estimate_hours"] == 60.5 and moved["handed_over_from_name"] == "Divya Dev"
    assert post(client, f"/api/planning/handovers/{titles['Docs update']['id']}", {"approve": False}).json()["handover"]["status"] == "kept"
    rj = post(client, f"/api/planning/handovers/{titles['COM-41: Fix retries']['id']}", {"approve": True}).json()
    assert "in Jira" in rj["handover"]["decided_note"] and get_db().tasks.find_one({"_id": t_jira["_id"]})["user_id"] == ids["e1"]
    assert post(client, f"/api/planning/handovers/{titles['Refund API']['id']}", {"approve": True}).status_code == 409
    assert get_db().tasks.find_one({"_id": t_late["_id"]})["user_id"] == ids["e1"] and get_db().tasks.find_one({"_id": t_ok["_id"]})["user_id"] == ids["e1"]
    as_(client, "E002", "Ravi12345")
    mine = {t["title"]: t for t in client.get("/api/tasks").json()["items"]}
    assert mine["Refund API"]["handed_over_from"] == "Divya Dev" and mine["Refund API"]["effort_hours"] == 60.5
    assert post(client, f"/api/planning/handovers/{titles['Docs update']['id']}", {"approve": True}).status_code == 404  # not the approver


def test_my_plan_avoids_busy_time_and_flags_risk(client, org):
    ids = people(client, org)
    z = planning.tz()
    d1 = MON
    get_db().calendar_events.insert_one({"_id": "ev1", "user_id": ids["e1"], "google_id": "g1", "title": "Private thing", "all_day": False, "busy": True,
                                         "start_date": d1.isoformat(), "start_time": "10:00", "end_date": d1.isoformat(), "end_time": "12:00",
                                         "start_utc": datetime.combine(d1, time(10), z).astimezone(timezone.utc),
                                         "end_utc": datetime.combine(d1, time(12), z).astimezone(timezone.utc)})
    as_(client, "E001", "Divya1234")
    post(client, "/api/tasks", {"title": "Write tests", "due_date": (MON + timedelta(days=2)).isoformat(), "estimate_hours": 5})
    post(client, "/api/tasks", {"title": "Huge migration", "due_date": MON.isoformat(), "estimate_hours": 80})
    tid = next(x["id"] for x in client.get("/api/tasks").json()["items"] if x["title"] == "Write tests")
    assert client.patch(f"/api/tasks/{tid}", json={"estimate_hours": 6, "skill": "Python"}, headers=H).json()["task"]["skill"] == "python"
    p = client.get("/api/planning/my-plan?days=14").json()
    busy = (datetime.combine(d1, time(10), z), datetime.combine(d1, time(12), z))
    for b in p["blocks"]:
        s, e = datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])
        assert not (s < busy[1] and e > busy[0])
        assert s.astimezone(z).time() >= time(9, 30) and e.astimezone(z).time() <= time(18, 30) and s.weekday() < 5
    assert [r["title"] for r in p["at_risk"]] == ["Huge migration"]
    assert p["capacity"]["load"] > 1
    c = client.get("/api/planning/commitments").json()
    assert {x["source"] for x in c["items"]} == {"own"} and round(sum(c["hours_by_source"].values()), 2) >= 80


def test_miss_rate_from_real_history(client, org):
    ids = people(client, org)
    now = datetime.now(timezone.utc)
    for due, days_late in ((T - timedelta(days=10), -1), (T - timedelta(days=9), 2), (T - timedelta(days=5), 0), (T - timedelta(days=4), 1)):
        _task(ids["e1"], "done", due.isoformat(), 2, status="done", completed_at=now - timedelta(days=(T - due).days - days_late))
    as_(client, "T001", "Arjun1234")
    m = client.get("/api/planning/team").json()["measures"]
    assert m["finished_90d"] == 4 and m["miss_rate"] == 0.5 and m["mean_lateness_days"] == 0.75
    p = {x["name"]: x for x in client.get("/api/planning/team").json()["items"]}["Divya Dev"]
    assert p["done"] == 4 and p["on_time"] == 2 and p["P"] == round(6 / 9, 2)  # Eq. 5


def test_assistant_planning_tools_respect_roles(client, org):
    from app.routers.assistant import run_tool
    ids = people(client, org)
    db = get_db()
    tl, e1 = db.users.find_one({"_id": ids["tl"]}), db.users.find_one({"_id": ids["e1"]})
    r = run_tool("suggest_assignee", {"due_date": (MON + timedelta(days=3)).isoformat()}, tl, [])
    assert {x["name"] for x in r["ranked"]} == {"Divya Dev", "Ravi Dev"}
    assert "people" in run_tool("get_team_load", {}, tl, [])
    assert "ranked" not in run_tool("suggest_assignee", {}, e1, []) and "people" not in run_tool("get_team_load", {}, e1, [])
    assert "capacity" in run_tool("plan_my_days", {"days": 5}, e1, [])
