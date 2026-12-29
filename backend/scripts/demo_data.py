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

DEMO_PASSWORD = "Welcome@2027"  # starter password; each person must change it at first sign-in
PEOPLE = [  # key, employee_id, name, role, department, designation, reports to (key), email
    ("MGR", "EMP101", "Karthik Iyer", "manager", "Engineering", "Engineering Manager", None, "achurajan17082006+karthik@gmail.com"),
    ("TL", "EMP102", "Meera Subramanian", "team_lead", "Engineering", "Tech Lead", "MGR", "achurajan17082006+meera@gmail.com"),
    ("E1", "EMP103", "Akshaya Rajan", "employee", "Engineering", "Software Engineer", "TL", "akshayar.cse2023@citchennai.net"),
    ("E2", "EMP104", "Divya Krishnan", "employee", "Engineering", "Frontend Developer", "TL", "achurajan17082006+divya@gmail.com"),
    ("E3", "EMP105", "Rahul Nair", "employee", "Engineering", "Backend Developer", "TL", "achurajan17082006+rahul@gmail.com"),
    ("E4", "EMP106", "Sneha Pillai", "employee", "Engineering", "QA Engineer", "TL", "achurajan17082006+sneha@gmail.com"),
]
SKILLS = {"E1": {"python": 0.8, "react": 0.7}, "E2": {"react": 0.9, "css": 0.8}, "E3": {"python": 0.9, "mongodb": 0.8},
          "E4": {"testing": 0.9, "automation": 0.7}, "TL": {"react": 0.8, "python": 0.8, "architecture": 0.8}}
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
    for emp, eid, name, role, dept, title, boss, email in PEOPLE:
        body = {"employee_id": eid, "name": name, "email": email, "role": role, "department": dept, "designation": title,
                "joined_on": str(today - timedelta(days=120 + 61 * len(uid)))}
        if boss:
            boss_role = next(p[3] for p in PEOPLE if p[0] == boss)
            body["team_lead_id" if boss_role == "team_lead" else "manager_id"] = uid[boss]
        res = call(hr["_id"], "POST", "/api/users", body)
        if res:
            uid[emp] = res["user"]["id"]
            db.users.update_one({"_id": uid[emp]}, {"$set": {"demo": True, "must_change_password": True,
                                                              "password_hash": hash_password(DEMO_PASSWORD)}})
    if len(uid) < len(PEOPLE):
        print("Couldn't add the sample people:\n  " + "\n  ".join(problems))
        return "failed: " + "; ".join(problems[:3])
    for emp, sk in SKILLS.items():
        call(uid["MGR"], "PUT", f"/api/planning/skills/{uid[emp]}", {"skills": sk})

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
        ("Acme Retail – Online Store Revamp", "ACME", "New storefront, checkout and order tracking for Acme Retail (client project).", "MGR",
         ["TL", "E1", "E2", "E3", "E4"], -45, 50,
         [("Checkout page redesign", "E2", "done", -12, "high", 12, "react"),
          ("Payment gateway integration (Razorpay)", "E3", "in_progress", 4, "high", 16, "python"),
          ("Order tracking API", "E1", "in_progress", 6, "high", 14, "python"),
          ("Product search with filters", "E2", "review", 2, "medium", 10, "react"),
          ("Regression suite for checkout", "E4", "in_progress", 5, "high", 8, "testing"),
          ("Performance audit – Lighthouse 90+", "E2", "todo", 15, "medium", 6, "css"),
          ("UAT sign-off with Acme", "TL", "todo", 20, "high", 4, "architecture"),
          ("Inventory sync with Acme ERP", "E3", "todo", 18, "medium", 12, "mongodb")],
         [("Sprint 4 demo to Acme", 7), ("Go-live", 45)]),
        ("FinCorp Mobile Banking App", "FIN", "Customer mobile app for FinCorp: accounts, UPI payments and statements (client project).", "MGR",
         ["TL", "E1", "E3", "E4"], -20, 80,
         [("Login with OTP and biometrics", "E1", "in_progress", 8, "high", 14, "react"),
          ("Account statement PDF service", "E3", "todo", 14, "medium", 10, "python"),
          ("Security test plan (OWASP MASVS)", "E4", "todo", 12, "high", 6, "testing"),
          ("API contract review with FinCorp", "TL", "done", -6, "medium", 3, "architecture")],
         [("Alpha build to FinCorp", 25)]),
        ("Payroll & HR Portal Upgrade", "HRP", "Internal: move payroll inputs and leave policies to the new HR portal.", "HR",
         ["E2", "E3"], -5, 60,
         [("Leave policy page", "E2", "in_progress", 9, "medium", 6, "react"),
          ("Payroll export to bank format", "E3", "todo", 16, "high", 8, "python")],
         [("Pilot with HR team", 30)]),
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
        ("TL", "E1", "Fix 500 error on order history page", "high", -2, 3, "open"),
        ("TL", "E2", "Update product card to new design", "medium", -1, 2, "done"),
        ("TL", "E3", "Add retries to payment webhook", "high", 2, 4, "in_progress"),
        ("TL", "E4", "Test coupon codes on checkout", "medium", 3, 3, "blocked"),
        ("TL", "E1", "Write API docs for order tracking", "low", 7, 3, "open"),
        ("MGR", "TL", "Prepare Acme sprint 4 demo", "high", 4, 4, "in_progress"),
        ("MGR", "TL", "Plan Q1 hiring for the web team", "medium", 12, 3, "open"),
        ("HR", "MGR", "Submit Q4 appraisal ratings", "high", 6, 2, "open"),
    ]
    for by, to, title, pri, due, est, status_ in assigned:
        t = call(uid[by], "POST", "/api/delegation", {"assignee_id": uid[to], "title": title, "priority": pri, "estimate_hours": est,
                                                       "due_date": str(workday(today + timedelta(days=max(due, 1)))), "force": True})
        tid = t and (t.get("id") or t.get("task", {}).get("id"))
        if tid and due < 0:  # the app won't take a past due date, so move it back afterwards to show late work
            db.tasks.update_one({"_id": tid}, {"$set": {"due_date": str(workday(today + timedelta(days=due), -1))}})
        if tid and status_ != "open":
            call(uid[to], "PATCH", f"/api/tasks/{tid}", {"status": status_, "note": "Waiting for the new SDK download link" if status_ == "blocked" else None})
    for emp, title, due in [("E1", "Complete POSH training", 3), ("E2", "Share design review notes", 1),
                            ("E3", "Renew AWS certification", 20), ("E4", "Update test data sheet", 2)]:
        call(uid[emp], "POST", "/api/tasks", {"title": title, "due_date": str(workday(today + timedelta(days=due)))})

    # 5. leave: approved, waiting and declined
    leaves = [("E1", "casual", 9, 10, "Family function in Madurai", None), ("E2", "sick", -6, -5, "Viral fever", True),
              ("E3", "earned", 16, 20, "Trip to Kerala", True), ("E4", "wfh", 2, 2, "Internet installation at home", None),
              ("E2", "casual", 4, 4, "Personal work", False), ("TL", "earned", 23, 24, "Sister's wedding", None),
              ("E1", "sick", -12, -12, "Dental appointment", True)]
    for emp, kind, a, b, why, decision in leaves:
        s, e = workday(today + timedelta(days=a)), workday(today + timedelta(days=b))
        if e < s:
            e = s
        lv = call(uid[emp], "POST", "/api/leaves", {"type": kind, "start_date": str(s), "end_date": str(e), "reason": why})
        lid = lv and (lv.get("id") or lv.get("leave", {}).get("id"))
        if lid and decision is not None:
            doc = db.leaves.find_one({"_id": lid}) or {}
            approver = doc.get("approver_id") or uid["MGR"]
            call(approver, "POST", f"/api/leaves/{lid}/decide", {"approve": decision, "note": "" if decision else "Release week, please move it"})

    # 6. timesheets: last 3 weeks submitted (2 approved), this week in progress
    proj_by_emp = {}
    for p in db.projects.find({"demo": True}):
        for m in p.get("member_ids", p.get("members", [])):
            proj_by_emp.setdefault(m, p["_id"])
    for emp in ("E1", "E2", "E3", "E4", "TL"):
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
    for org, req, title, off, at, mins in [("MGR", ["TL"], "Weekly engineering sync", 1, "10:00", 30),
                                           ("TL", ["E1", "E2", "E3", "E4"], "Acme sprint planning", 2, "11:00", 60),
                                           ("TL", ["E1", "E3", "E4"], "FinCorp design review", 5, "15:00", 45),
                                           ("MGR", ["TL", "E1", "E2", "E3", "E4"], "Monthly town hall", 8, "16:00", 30)]:
        d = workday(today + timedelta(days=off))
        call(uid[org], "POST", "/api/meetings", {"title": title, "required": [uid[r] for r in req], "date": str(d), "start": at,
                                                 "duration": mins, "add_meet": False, "video": "none", "force": True})

    uid.pop("HR", None)
    print(f"Added {len(uid)} sample people with projects, tasks, leave, timesheets and meetings.")
    print(f"Sign-ins (first password for all: {DEMO_PASSWORD}, each must change it): EMP101 manager, EMP102 team lead, EMP103-EMP106 employees.")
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
