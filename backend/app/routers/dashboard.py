"""One dashboard endpoint; what it returns depends on the caller's role."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from .. import audit
from ..db import get_db
from ..deps import ready_user
from ..models import ROLE_LABELS, public_user
from .tasks import public_task, task_counts, today
from .calendar import who_is_away
from .leave import LEAVE_LABEL, can_decide, managed_ids

router = APIRouter(prefix="/api", tags=["dashboard"])

CAPABILITIES = {
    "employee": ["See tasks the AI found in your work email, and tasks assigned to you", "See your tasks, Google Calendar, leave and holidays on one calendar", "Find a time everyone is free and send meeting invites", "Apply for leave and see who's away", "See your profile and who you report to", "See your teammates and how to reach them",
                 "Change your password and see your last sign-in"],
    "team_lead": ["See your own tasks from email, and how busy each team member is (counts only)", "Assign tasks to your team and follow them up", "Approve or decline your team's leave", "See everyone in your team and their contact details", "Spot new joiners and team members who haven't signed in yet",
                  "See who you report to"],
    "manager": ["See your own tasks from email, and open and overdue work per team (counts only)", "Assign tasks to your Team Leads and their teams", "Approve leave for your Team Leads and their teams", "See every team and Team Lead that reports to you", "See headcount by team and department",
                "Find people in your teams who have no Team Lead yet"],
    "hr": ["See your own tasks from email, and how many people have connected Gmail", "Keep the holiday list and approve anyone's leave", "Import holidays and leave from Excel; the AI reads messy sheets", "Add employees and give them a role, team and manager", "Reset passwords and unlock accounts",
           "Deactivate leavers and reactivate returners", "See headcount by role and department, and the sign-in audit log"],
}


def _names(db):
    return {u["_id"]: u["name"] for u in db.users.find({}, {"name": 1})}


def _contact(u: dict | None) -> dict | None:
    if not u:
        return None
    return {"id": u["_id"], "name": u["name"], "employee_id": u["employee_id"], "email": u["email"],
            "phone": u.get("phone"), "designation": u.get("designation"), "role_label": ROLE_LABELS[u["role"]]}


def _recent_joiner(u: dict, since: datetime) -> bool:
    j = u.get("joined_on")
    return bool(j) and j >= since


@router.get("/dashboard")
def dashboard(user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    names = _names(db)
    role = user["role"]
    me = user["_id"]
    since = datetime.now(timezone.utc) - timedelta(days=30)
    out: dict = {"role": role, "role_label": ROLE_LABELS[role], "me": public_user(user, names, full=True),
                 "capabilities": CAPABILITIES[role]}
    mine = task_counts(db, [me])[me]
    ds = today().isoformat()
    upcoming = list(db.tasks.find({"user_id": me, "status": {"$in": ["open", "in_progress", "blocked"]}, "due_date": {"$ne": None}}).sort([("due_date", 1), ("due_time", 1)]).limit(5))
    acct = db.gmail_accounts.find_one({"user_id": me}, {"email": 1, "last_sync_at": 1, "last_error": 1})
    ds_end = (today() + timedelta(days=60)).isoformat()
    out["holidays_next"] = [{"date": h["date"], "name": h["name"], "optional": h.get("optional", False)}
                            for h in db.holidays.find({"date": {"$gte": ds, "$lte": ds_end}}).sort("date", 1).limit(4)]
    out["my_leave"] = [{"id": lv["_id"], "type_label": LEAVE_LABEL.get(lv["type"], "Leave"), "start_date": lv["start_date"], "end_date": lv["end_date"],
                        "days": lv["days"], "status": lv["status"]}
                       for lv in db.leaves.find({"user_id": me, "status": {"$in": ["pending", "approved"]}, "end_date": {"$gte": ds}}).sort("start_date", 1).limit(4)]
    out["away"] = who_is_away(user)
    from .meetings import upcoming_for
    out["meetings_next"] = upcoming_for(me)
    from .projects import my_projects
    out["projects"] = my_projects(user)
    out["assigned_to_me"] = {"open": db.tasks.count_documents({"user_id": me, "assigned_by": {"$nin": [None, me]}, "status": {"$in": ["open", "in_progress", "blocked"]}}),
                             "overdue": db.tasks.count_documents({"user_id": me, "assigned_by": {"$nin": [None, me]}, "status": {"$in": ["open", "in_progress", "blocked"]}, "due_date": {"$lt": ds, "$ne": None}})}
    if role != "employee":
        from .delegation import team_followup_stats
        out["delegation"] = team_followup_stats(user)
        from .jira_routes import sprint_workload
        out["sprints"] = sprint_workload(user)[:2]
    ids = list(managed_ids(user)) + ([me] if can_decide(user, me) else [])
    out["pending_approvals"] = db.leaves.count_documents({"user_id": {"$in": ids}, "status": "pending"}) if ids else 0
    out["my_tasks"] = {**mine, "next": [public_task(x) for x in upcoming], "today": ds,
                       "gmail": {"connected": bool(acct), "email": acct["email"] if acct else None,
                                 "last_sync_at": acct["last_sync_at"].isoformat() if acct and acct.get("last_sync_at") else None,
                                 "last_error": acct.get("last_error") if acct else None}}

    if role == "employee":
        tl = db.users.find_one({"_id": user.get("team_lead_id")}) if user.get("team_lead_id") else None
        mgr = db.users.find_one({"_id": user.get("manager_id")}) if user.get("manager_id") else None
        mates = list(db.users.find({"team_lead_id": user.get("team_lead_id"), "active": True, "_id": {"$ne": me}}).sort("name", 1)) if tl else []
        out.update(team_lead=_contact(tl), manager=_contact(mgr), teammates=[public_user(u, names) for u in mates])

    elif role == "team_lead":
        team = list(db.users.find({"team_lead_id": me}).sort("name", 1))
        active = [u for u in team if u.get("active", True)]
        mgr = db.users.find_one({"_id": user.get("manager_id")}) if user.get("manager_id") else None
        out.update(
            manager=_contact(mgr),
            stats={"team_size": len(active), "inactive": len(team) - len(active),
                   "new_joiners": sum(_recent_joiner(u, since) for u in active),
                   "not_signed_in": sum(1 for u in active if not u.get("last_login_at"))},
            team=[public_user(u, names, full=True) for u in team],
            by_designation=[{"name": k, "count": v} for k, v in Counter(u.get("designation") or "—" for u in active).most_common()],
        )
        load = task_counts(db, [u["_id"] for u in active])
        connected = {a["user_id"] for a in db.gmail_accounts.find({"user_id": {"$in": [u["_id"] for u in active]}}, {"user_id": 1})}
        out["workload"] = [{"id": u["_id"], "name": u["name"], "gmail_connected": u["_id"] in connected, **load[u["_id"]]} for u in active]

    elif role == "manager":
        tls = list(db.users.find({"manager_id": me, "role": "team_lead", "active": True}).sort("name", 1))
        tl_ids = [t["_id"] for t in tls]
        people = list(db.users.find({"active": True, "$or": [{"manager_id": me}, {"team_lead_id": {"$in": tl_ids}}]}))
        employees = [u for u in people if u["role"] == "employee"]
        teams = [{"team_lead": _contact(t), "members": sum(1 for u in employees if u.get("team_lead_id") == t["_id"])} for t in tls]
        unassigned = [public_user(u, names) for u in employees if not u.get("team_lead_id")]
        out.update(
            stats={"team_leads": len(tls), "headcount": len(people), "employees": len(employees),
                   "unassigned": len(unassigned), "new_joiners": sum(_recent_joiner(u, since) for u in people)},
            teams=teams, unassigned=unassigned,
            by_department=[{"name": k, "count": v} for k, v in Counter(u.get("department") or "—" for u in people).most_common()],
        )
        load = task_counts(db, [u["_id"] for u in people])
        def team_load(members):
            return {k: sum(load[m][k] for m in members) for k in ("open", "overdue", "due_week", "done_7d")}
        out["team_workload"] = [{"team_lead": t["name"], **team_load([t["_id"]] + [u["_id"] for u in employees if u.get("team_lead_id") == t["_id"]])} for t in tls]
        direct = [u["_id"] for u in employees if not u.get("team_lead_id")]
        if direct:
            out["team_workload"].append({"team_lead": "No Team Lead", **team_load(direct)})

    else:  # hr
        users = list(db.users.find({}))
        active = [u for u in users if u.get("active", True)]
        now = datetime.now(timezone.utc)
        out.update(
            stats={"total": len(users), "active": len(active), "inactive": len(users) - len(active),
                   "new_joiners": sum(_recent_joiner(u, since) for u in active),
                   "pending_first_login": sum(1 for u in active if u.get("must_change_password")),
                   "locked": sum(1 for u in active if u.get("locked_until") and u["locked_until"] > now),
                   "employees_without_team_lead": sum(1 for u in active if u["role"] == "employee" and not u.get("team_lead_id"))},
            by_role=[{"role": r, "name": ROLE_LABELS[r], "count": sum(1 for u in active if u["role"] == r)} for r in ROLE_LABELS],
            by_department=[{"name": k, "count": v} for k, v in Counter(u.get("department") or "—" for u in active).most_common()],
            recent_activity=audit.recent(12),
        )
        out["stats"]["gmail_connected"] = db.gmail_accounts.count_documents({"user_id": {"$in": [u["_id"] for u in active]}})
    return out
