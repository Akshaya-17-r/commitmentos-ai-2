"""Fills CommitmentOS with sample people and work so every page has something to show.

    backend\\.venv\\Scripts\\python backend\\scripts\\demo_data.py           add the sample data
    backend\\.venv\\Scripts\\python backend\\scripts\\demo_data.py --remove  take all of it out again

Everything goes in through the app's own API code, so it follows the same rules and checks as
real use. The sample people are invented, use @example.com addresses and are marked demo=True.
While this runs, every outside service is switched off, so nothing is posted to Slack, Teams,
Zoom, Notion, Jira or n8n and nothing is added to anyone's Google Calendar.
The sample people can sign in with the password printed at the end.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OFF = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GEMINI_API_KEY", "ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET",
       "NOTION_TOKEN", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "TEAMS_WORKFLOW_URL", "MS_CLIENT_ID", "MS_CLIENT_SECRET",
       "JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "N8N_WEBHOOK_URL")

DEMO_PASSWORD = "Demo@2026"
PEOPLE = [  # employee_id, name, role, department, designation, reports to (employee_id)
    ("D-MGR1", "Priya Raman", "manager", "Engineering", "Engineering Manager", None),
    ("D-MGR2", "Karthik Iyer", "manager", "Product", "Product Manager", None),
    ("D-TL1", "Meera Subramanian", "team_lead", "Engineering", "Tech Lead – Web", "D-MGR1"),
    ("D-TL2", "Arjun Menon", "team_lead", "Engineering", "Tech Lead – Mobile", "D-MGR1"),
    ("D-E01", "Divya Krishnan", "employee", "Engineering", "Frontend Developer", "D-TL1"),
    ("D-E02", "Rahul Nair", "employee", "Engineering", "Backend Developer", "D-TL1"),
    ("D-E03", "Sneha Pillai", "employee", "Engineering", "QA Engineer", "D-TL1"),
    ("D-E04", "Vikram Reddy", "employee", "Engineering", "Android Developer", "D-TL2"),
    ("D-E05", "Lakshmi Venkat", "employee", "Engineering", "iOS Developer", "D-TL2"),
    ("D-E06", "Naveen Kumar", "employee", "Engineering", "DevOps Engineer", "D-TL2"),
    ("D-E07", "Ananya Bose", "employee", "Product", "UX Designer", "D-MGR2"),
    ("D-E08", "Farhan Ali", "employee", "Product", "Business Analyst", "D-MGR2"),
]
SKILLS = {"D-E01": {"react": 0.9, "css": 0.8}, "D-E02": {"python": 0.9, "mongodb": 0.7}, "D-E03": {"testing": 0.9, "python": 0.5},
          "D-E04": {"android": 0.9, "kotlin": 0.8}, "D-E05": {"ios": 0.9, "swift": 0.8}, "D-E06": {"devops": 0.9, "python": 0.6},
          "D-E07": {"design": 0.9, "figma": 0.9}, "D-E08": {"analysis": 0.8, "sql": 0.7}, "D-TL1": {"react": 0.8, "python": 0.8},
          "D-TL2": {"android": 0.7, "ios": 0.7}}
REF_FIELDS = ("user_id", "assignee_id", "assigned_by", "organizer_id", "created_by", "owner_id", "actor_id", "target_id",
              "approver_id", "from_id", "to_id", "leader_id")


def workday(d: date, step: int = 1) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=step)
    return d


def remove(db) -> None:
    ids = [u["_id"] for u in db.users.find({"demo": True}, {"_id": 1})]
    pids = [p["_id"] for p in db.projects.find({"demo": True}, {"_id": 1})]
    total = 0
    for name in db.list_collection_names():
        if name == "users":
            continue
        ors = [{f: {"$in": ids}} for f in REF_FIELDS] + [{"members": {"$in": ids}}, {"required": {"$in": ids}}]
        if pids:
            ors += [{"project_id": {"$in": pids}}]
        if name == "projects":
            ors = [{"demo": True}]
        if name == "holidays":
            ors = [{"source": "demo"}]
        total += db[name].delete_many({"$or": ors}).deleted_count
    total += db.users.delete_many({"demo": True}).deleted_count
    print(f"Removed {len(ids)} sample people and {total} records in all.")


def main(argv: list[str] | None = None, log=print) -> str:
    """Adds (or with --remove takes out) the sample data. Returns a one-line result."""
    from fastapi.testclient import TestClient
    from app import db as dbm
    from app.deps import current_user, ready_user
    from app.main import create_app
    from app.security import hash_password
    print = log  # noqa: A001
    argv = sys.argv if argv is None else argv
    app = create_app()
    db = dbm.get_db() if dbm._db is not None else dbm.connect()
    if "--remove" in argv:
        remove(db)
        return "removed"
    if db.users.find_one({"demo": True}):
        print("Sample data is already there. To start again: demo_data.py --remove, then run it once more.")
        return "already there"
    hr = db.users.find_one({"role": "hr", "active": True})
    if not hr:
        print("Create the HR account first (open http://localhost:5173 and finish setup).")
        return "no HR account"

    acting = {"id": hr["_id"]}
    app.dependency_overrides[current_user] = lambda: db.users.find_one({"_id": acting["id"]})
    app.dependency_overrides[ready_user] = lambda: db.users.find_one({"_id": acting["id"]})
    c = TestClient(app, headers={"X-Requested-With": "CommitmentOS"})
    problems: list[str] = []

    def call(who: str, method: str, path: str, body=None, ok=(200, 201)):
        acting["id"] = who
        r = c.request(method, path, json=body)
        if r.status_code not in ok:
            problems.append(f"{method} {path}: {r.status_code} {r.text[:160]}")
            return None
        return r.json() if r.text else {}

    today = date.today()
    monday = today - timedelta(days=today.weekday())

    # 1. people
    uid: dict[str, str] = {}
    for emp, name, role, dept, title, boss in PEOPLE:
        body = {"employee_id": emp, "name": name, "email": f"{name.split()[0].lower()}.{emp.lower()}@example.com", "role": role,
                "department": dept, "designation": title, "joined_on": str(today - timedelta(days=90 + 37 * len(uid)))}
        if boss:
            boss_role = next(p[2] for p in PEOPLE if p[0] == boss)
            body["team_lead_id" if boss_role == "team_lead" else "manager_id"] = uid[boss]
        res = call(hr["_id"], "POST", "/api/users", body)
        if res:
            uid[emp] = res["user"]["id"]
            db.users.update_one({"_id": uid[emp]}, {"$set": {"demo": True, "must_change_password": False,
                                                              "password_hash": hash_password(DEMO_PASSWORD)}})
    if len(uid) < len(PEOPLE):
        print("Couldn't add the sample people:\n  " + "\n  ".join(problems))
        return "failed: " + "; ".join(problems[:3])
    for emp, sk in SKILLS.items():
        call(uid["D-MGR1"] if emp != "D-E07" and emp != "D-E08" else uid["D-MGR2"], "PUT", f"/api/planning/skills/{uid[emp]}", {"skills": sk})

    # 2. holidays (skipped if HR already has that date)
    for d, name in [(date(today.year, 12, 25), "Christmas"), (date(today.year + 1, 1, 1), "New Year's Day"),
                    (date(today.year + 1, 1, 15), "Pongal"), (date(today.year + 1, 1, 26), "Republic Day"),
                    (date(today.year + 1, 4, 14), "Tamil New Year"), (date(today.year + 1, 5, 1), "May Day"),
                    (date(today.year + 1, 8, 15), "Independence Day"), (date(today.year + 1, 10, 2), "Gandhi Jayanti")]:
        if d >= today - timedelta(days=1) and not db.holidays.find_one({"date": d.isoformat()}):
            res = call(hr["_id"], "POST", "/api/holidays", {"date": str(d), "name": name}, ok=(200, 201, 409, 422))
            if res and res.get("id"):
                db.holidays.update_one({"_id": res["id"]}, {"$set": {"source": "demo"}})
    db.holidays.update_many({"name": {"$in": ["Christmas", "New Year's Day", "Pongal", "Republic Day", "Tamil New Year", "May Day",
                                               "Independence Day", "Gandhi Jayanti"]}, "source": {"$ne": "import"}, "created_by": hr["_id"],
                             "created_at": {"$exists": True}}, {"$set": {"source": "demo"}})

    # 3. projects with board tasks and milestones
    projects = [
        ("Customer Portal 2.0", "CP", "New self-service portal for customers: sign-in, tickets and invoices.", "D-MGR1",
         ["D-TL1", "D-E01", "D-E02", "D-E03"], -40, 60,
         [("Design the new login screen", "D-E01", "done", -10, "high", 6, "css"),
          ("Build login page in React", "D-E01", "done", -5, "high", 10, "react"),
          ("Ticket list API", "D-E02", "in_progress", 3, "high", 14, "python"),
          ("Invoice download as PDF", "D-E02", "todo", 12, "medium", 8, "python"),
          ("Ticket list page", "D-E01", "in_progress", 6, "medium", 12, "react"),
          ("Regression tests for sign-in", "D-E03", "review", 2, "medium", 6, "testing"),
          ("Accessibility review", "D-E01", "todo", 20, "low", 4, "css"),
          ("Load test the ticket API", "D-E03", "todo", 15, "medium", 5, "testing")],
         [("Beta for 20 customers", 14), ("Public launch", 55)]),
        ("Mobile App Launch", "MOB", "Android and iOS apps with push notifications.", "D-MGR1",
         ["D-TL2", "D-E04", "D-E05", "D-E06"], -25, 75,
         [("Set up CI builds for both apps", "D-E06", "done", -8, "high", 8, "devops"),
          ("Android home screen", "D-E04", "in_progress", 4, "high", 16, "android"),
          ("iOS home screen", "D-E05", "in_progress", 5, "high", 16, "ios"),
          ("Push notification service", "D-E06", "todo", 10, "medium", 12, "devops"),
          ("Play Store listing", "D-E04", "todo", 30, "low", 3, "android"),
          ("App Store review checklist", "D-E05", "todo", 32, "low", 3, "ios")],
         [("Internal test build", 7), ("Store release", 70)]),
        ("HR Onboarding Revamp", "HRO", "A smoother first week for new joiners.", "HR",
         ["D-E07", "D-E08"], 0, 90,
         [("Interview 5 recent joiners", "D-E08", "in_progress", 5, "medium", 6, "analysis"),
          ("Map the current onboarding steps", "D-E08", "todo", 12, "medium", 5, "analysis"),
          ("Welcome kit design", "D-E07", "todo", 25, "low", 6, "design")],
         [("Findings shared", 21)]),
    ]
    uid["HR"] = hr["_id"]
    for name, key, about, owner, members, s_off, e_off, tasks, miles in projects:
        p = call(uid[owner], "POST", "/api/projects", {"name": name, "key": key, "description": about,
                                                       "member_ids": [uid[m] for m in members],
                                                       "start_date": str(today + timedelta(days=s_off)),
                                                       "end_date": str(today + timedelta(days=e_off))})
        if not p:
            continue
        pid = p.get("id") or p.get("project", {}).get("id")
        db.projects.update_one({"_id": pid}, {"$set": {"demo": True}})
        call(uid[owner], "PATCH", f"/api/projects/{pid}", {"status": "planning" if s_off >= 0 else "active"})
        for mname, off in miles:
            call(uid[owner], "POST", f"/api/projects/{pid}/milestones", {"name": mname, "due_date": str(workday(today + timedelta(days=off)))})
        for title, who, col, due, pri, est, skill in tasks:
            t = call(uid[owner], "POST", f"/api/projects/{pid}/tasks", {"title": title, "assignee_id": uid[who], "column": "todo",
                                                                        "due_date": str(workday(today + timedelta(days=due))),
                                                                        "priority": pri, "estimate_hours": est, "skill": skill})
            tid = t and (t.get("id") or t.get("task", {}).get("id"))
            if tid and col != "todo":
                call(uid[owner], "PATCH", f"/api/projects/{pid}/tasks/{tid}", {"column": col})

    # 4. tasks given by leads and managers (some done, some late, one blocked)
    assigned = [
        ("D-TL1", "D-E01", "Fix layout bug on Safari", "high", -2, 3, "done"),
        ("D-TL1", "D-E02", "Add index on tickets.created_at", "medium", -1, 2, "open"),
        ("D-TL1", "D-E03", "Write test plan for invoices", "medium", 4, 4, "in_progress"),
        ("D-TL2", "D-E04", "Update Android SDK to latest", "medium", 2, 3, "blocked"),
        ("D-TL2", "D-E05", "Fix crash on iOS 18 launch", "high", 1, 4, "in_progress"),
        ("D-TL2", "D-E06", "Rotate staging certificates", "high", -3, 2, "open"),
        ("D-MGR1", "D-TL1", "Plan Q1 hiring for web team", "medium", 9, 3, "open"),
        ("D-MGR1", "D-TL2", "Share mobile release plan", "high", 3, 2, "in_progress"),
        ("D-MGR2", "D-E08", "Collect feedback from sales team", "low", 7, 3, "open"),
        ("D-MGR2", "D-E07", "Refresh brand colours in Figma", "low", -6, 5, "done"),
    ]
    for by, to, title, pri, due, est, status_ in assigned:
        t = call(uid[by], "POST", "/api/delegation", {"assignee_id": uid[to], "title": title, "priority": pri, "estimate_hours": est,
                                                       "due_date": str(workday(today + timedelta(days=max(due, 1)))), "force": True})
        tid = t and (t.get("id") or t.get("task", {}).get("id"))
        if tid and due < 0:  # the app won't take a past due date, so move it back afterwards to show late work
            db.tasks.update_one({"_id": tid}, {"$set": {"due_date": str(workday(today + timedelta(days=due), -1))}})
        if tid and status_ != "open":
            call(uid[to], "PATCH", f"/api/tasks/{tid}", {"status": status_, "note": "Waiting for the new SDK download link" if status_ == "blocked" else None})
    for title, pri, due in [("Review December leave report", "medium", 1), ("Plan new-joiner induction for January", "high", 5),
                            ("Update holiday list for next year", "low", 8)]:
        call(uid["D-MGR2"], "POST", "/api/delegation", {"assignee_id": uid["D-E08"], "title": title, "priority": pri,
                                                        "due_date": str(workday(today + timedelta(days=due))), "force": True})
    for emp, title, due in [("D-E01", "Read the design system notes", 2), ("D-E02", "Prepare demo for Friday", 1),
                            ("D-E04", "Book cab for team outing", 3), ("D-E05", "Renew Apple developer account", 6)]:
        call(uid[emp], "POST", "/api/tasks", {"title": title, "due_date": str(workday(today + timedelta(days=due)))})

    # 5. leave: approved, waiting and declined
    leaves = [("D-E01", "casual", 10, 11, "Family function", True), ("D-E03", "sick", -7, -6, "Fever", True),
              ("D-E04", "earned", 14, 18, "Trip to Kerala", None), ("D-E05", "wfh", 2, 2, "Plumber visit at home", True),
              ("D-E06", "casual", 6, 6, "Bank work", False), ("D-E08", "earned", 20, 22, "Sister's wedding", None),
              ("D-E02", "sick", -12, -12, "Dentist", True)]
    for emp, kind, a, b, why, decision in leaves:
        s, e = workday(today + timedelta(days=a)), workday(today + timedelta(days=b))
        if e < s:
            e = s
        lv = call(uid[emp], "POST", "/api/leaves", {"type": kind, "start_date": str(s), "end_date": str(e), "reason": why})
        lid = lv and (lv.get("id") or lv.get("leave", {}).get("id"))
        if lid and decision is not None:
            doc = db.leaves.find_one({"_id": lid}) or {}
            approver = doc.get("approver_id") or uid["D-MGR1"]
            call(approver, "POST", f"/api/leaves/{lid}/decide", {"approve": decision, "note": "" if decision else "Release week, please move it"})

    # 6. timesheets: last 3 weeks submitted (2 approved), this week in progress
    proj_by_emp = {}
    for p in db.projects.find({"demo": True}):
        for m in p.get("member_ids", p.get("members", [])):
            proj_by_emp.setdefault(m, p["_id"])
    for emp in ("D-E01", "D-E02", "D-E03", "D-E04", "D-E05", "D-E06", "D-E07", "D-E08"):
        u = uid[emp]
        for w in (3, 2, 1, 0):
            start = monday - timedelta(weeks=w)
            days = [start + timedelta(days=i) for i in range(5) if start + timedelta(days=i) <= today]
            if not days:
                continue
            hours = {str(d): 6.0 + (hash((emp, str(d))) % 3) for d in days}
            rows = [{"project_id": proj_by_emp.get(u), "label": "" if proj_by_emp.get(u) else "Project work", "hours": hours},
                    {"label": "Meetings", "hours": {str(d): 1.0 for d in days}}]
            call(u, "PUT", "/api/timesheets/week", {"start": str(start), "rows": rows})
            if w >= 1:
                call(u, "POST", "/api/timesheets/submit", {"start": str(start)})
                sheet = db.timesheets.find_one({"user_id": u, "week_start": str(start)}) or db.timesheets.find_one({"user_id": u, "start": str(start)})
                if sheet and w >= 2:
                    me = db.users.find_one({"_id": u})
                    call(me.get("team_lead_id") or me.get("manager_id"), "POST", f"/api/timesheets/{sheet['_id']}/decide", {"approve": True})

    # 7. meetings (organised by sample people, no video link, nothing sent anywhere)
    for org, req, title, off, at, mins in [("D-MGR1", ["D-TL1", "D-TL2"], "Weekly engineering sync", 1, "10:00", 30),
                                           ("D-TL1", ["D-E01", "D-E02", "D-E03"], "Customer Portal sprint planning", 4, "11:00", 60),
                                           ("D-TL2", ["D-E04", "D-E05", "D-E06"], "Mobile stand-up", 1, "09:30", 15),
                                           ("D-MGR2", ["D-E07", "D-E08"], "Onboarding research review", 6, "15:00", 45)]:
        d = workday(today + timedelta(days=off))
        call(uid[org], "POST", "/api/meetings", {"title": title, "required": [uid[r] for r in req], "date": str(d), "start": at,
                                                 "duration": mins, "add_meet": False, "video": "none", "force": True})

    uid.pop("HR", None)
    print(f"Added {len(uid)} sample people with projects, tasks, leave, timesheets and meetings.")
    print(f"Sample sign-ins (password for all: {DEMO_PASSWORD}): D-MGR1 = manager, D-TL1 = team lead, D-E01 = employee.")
    print("To remove it all later: backend\\.venv\\Scripts\\python backend\\scripts\\demo_data.py --remove")
    if problems:
        print(f"\n{len(problems)} items were skipped:")
        for p in problems[:25]:
            print("  " + p)
    return f"added {len(uid)} people" + (f", {len(problems)} skipped: " + "; ".join(problems[:3]) if problems else "")


if __name__ == "__main__":
    os.chdir(HERE)  # so backend/.env is found
    sys.path.insert(0, str(HERE))
    for k in OFF:
        os.environ[k] = ""  # outside services off for this run only; backend/.env is not changed
    os.environ["AI_PROVIDER"] = "gemini"
    main()
