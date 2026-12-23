"""Phase 14: timesheets and effort.

People log hours against their tasks or projects (or "Other"), fill a weekly sheet, and submit it to the same
person who approves their leave. Approved weeks are locked. Logged hours feed back into planning (the
remaining effort of a task) and show planned vs actual effort per task, project and person.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import audit, notify, planning
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from .leave import approver_for, can_decide, managed_ids

router = APIRouter(prefix="/api/timesheets", tags=["timesheets"], dependencies=[Depends(csrf_guard)])
leaders = require_roles("team_lead", "manager", "hr")
LOCKED = ("submitted", "approved")
MAX_BACK_DAYS = 62


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _today() -> date:
    return date.fromisoformat(planning.today_str())


def _sheet(user_id: str, week: date) -> dict:
    return get_db().timesheets.find_one({"_id": f"{user_id}:{week.isoformat()}"}) or {
        "_id": f"{user_id}:{week.isoformat()}", "user_id": user_id, "week": week.isoformat(), "status": "draft"}


def recount(task_ids: set[str]) -> None:
    """Keep each task's logged hours in step with its entries (used by planning and effort)."""
    db = get_db()
    for tid in task_ids:
        if not tid:
            continue
        total = sum(e["hours"] for e in db.time_entries.find({"task_id": tid}, {"hours": 1}))
        db.tasks.update_one({"_id": tid}, {"$set": {"logged_hours": round(total, 2)}})


def _resolve_target(user: dict, task_id: str | None, project_id: str | None) -> tuple[str | None, str | None, str]:
    """What an entry is for, checked: your own task, or a project you're in, or neither ("Other")."""
    db = get_db()
    if task_id:
        t = db.tasks.find_one({"_id": task_id})
        if not t or t["user_id"] != user["_id"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You can log time only on your own tasks.")
        return task_id, t.get("project_id"), t["title"]
    if project_id:
        p = db.projects.find_one({"_id": project_id})
        if not p or (user["_id"] not in p.get("member_ids", []) and p["owner_id"] != user["_id"]):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You can log time only on projects you're in.")
        return None, project_id, p["name"]
    return None, None, ""


def _check_date(d: date) -> None:
    t = _today()
    if d > t:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You can't log time for a day that hasn't happened yet.")
    if d < t - timedelta(days=MAX_BACK_DAYS):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That's more than two months ago. Ask HR to fix older time.")


def _check_open(user_id: str, d: date) -> None:
    sh = _sheet(user_id, monday(d))
    if sh["status"] in LOCKED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The week of {monday(d).strftime('%d %b')} is {sh['status']}. "
                                                      + ("Ask your approver to send it back." if sh["status"] == "approved" else "Withdraw it to change it."))


def _day_total(user_id: str, d: date, exclude: str | None = None) -> float:
    q = {"user_id": user_id, "date": d.isoformat()}
    if exclude:
        q["_id"] = {"$ne": exclude}
    return sum(e["hours"] for e in get_db().time_entries.find(q, {"hours": 1}))


# ---------------------------------------------------------------- single entries ("Log time" on a task)

class EntryIn(BaseModel):
    date: date
    hours: float = Field(gt=0, le=24)
    task_id: str | None = None
    project_id: str | None = None
    label: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=200)

    @field_validator("hours")
    @classmethod
    def _quarter(cls, v: float) -> float:
        return round(v * 4) / 4 or 0.25


@router.post("/entries", status_code=201)
def add_entry(body: EntryIn, user: dict = Depends(ready_user)) -> dict:
    _check_date(body.date)
    _check_open(user["_id"], body.date)
    task_id, project_id, title = _resolve_target(user, body.task_id, body.project_id)
    if _day_total(user["_id"], body.date) + body.hours > 24:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That would be more than 24 hours in one day.")
    now = datetime.now(timezone.utc)
    doc = {"_id": uuid.uuid4().hex, "user_id": user["_id"], "date": body.date.isoformat(), "hours": body.hours, "task_id": task_id,
           "project_id": project_id, "label": title or body.label.strip() or "Other", "note": body.note.strip(), "created_at": now, "updated_at": now}
    get_db().time_entries.insert_one(doc)
    recount({task_id})
    _touch(user["_id"], body.date)
    return _public_entry(doc)


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: str, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    e = db.time_entries.find_one({"_id": entry_id, "user_id": user["_id"]})
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    _check_open(user["_id"], date.fromisoformat(e["date"]))
    db.time_entries.delete_one({"_id": entry_id})
    recount({e.get("task_id")})
    return {"ok": True}


def _public_entry(e: dict) -> dict:
    return {k: e.get(k) for k in ("date", "hours", "task_id", "project_id", "label", "note")} | {"id": e["_id"]}


def _touch(user_id: str, d: date) -> None:
    """A rejected week goes back to draft as soon as it's edited."""
    get_db().timesheets.update_one({"_id": f"{user_id}:{monday(d).isoformat()}", "status": "rejected"}, {"$set": {"status": "draft"}})


# ---------------------------------------------------------------- the weekly sheet

def _expected(user: dict, week: date) -> dict[str, float]:
    """Hours expected each day: H on working days, 0 on weekends, holidays and approved leave."""
    days = [week + timedelta(days=i) for i in range(7)]
    hol = planning._holidays(days[0], days[-1])  # noqa: SLF001
    leave = planning._leave_days([user["_id"]], days[0], days[-1])[user["_id"]]  # noqa: SLF001
    H = planning.hours_per_day()
    return {d.isoformat(): (0.0 if d.weekday() >= 5 or d.isoformat() in hol or d.isoformat() in leave else H) for d in days}


def week_view(owner: dict, week: date, viewer: dict) -> dict:
    db = get_db()
    days = [(week + timedelta(days=i)).isoformat() for i in range(7)]
    entries = list(db.time_entries.find({"user_id": owner["_id"], "date": {"$gte": days[0], "$lte": days[-1]}}))
    rows: dict[str, dict] = {}
    for e in entries:
        key = e.get("task_id") or (f"p:{e['project_id']}" if e.get("project_id") else f"o:{e['label']}")
        r = rows.setdefault(key, {"key": key, "task_id": e.get("task_id"), "project_id": e.get("project_id"), "label": e["label"], "hours": {}, "notes": []})
        r["hours"][e["date"]] = round(r["hours"].get(e["date"], 0) + e["hours"], 2)
        if e.get("note"):
            r["notes"].append(e["note"])
    sh = _sheet(owner["_id"], week)
    exp = _expected(owner, week)
    per_day = {d: round(sum(r["hours"].get(d, 0) for r in rows.values()), 2) for d in days}
    total = round(sum(per_day.values()), 2)
    mine = viewer["_id"] == owner["_id"]
    out = {"week": week.isoformat(), "days": days, "today": _today().isoformat(), "owner": {"id": owner["_id"], "name": owner["name"]},
           "status": sh["status"], "note": sh.get("note"), "submitted_at": sh.get("submitted_at"), "decided_by_name": sh.get("decided_by_name"),
           "rows": sorted(rows.values(), key=lambda r: r["label"].lower()), "per_day": per_day, "expected": exp,
           "total": total, "expected_total": round(sum(exp.values()), 2), "editable": mine and sh["status"] not in LOCKED,
           "can_decide": not mine and sh["status"] == "submitted" and can_decide(viewer, owner["_id"])}
    if mine:
        open_tasks = db.tasks.find({"user_id": owner["_id"], "status": {"$in": ["open", "in_progress", "blocked"]}}, {"title": 1, "project_id": 1}).limit(40)
        projects = db.projects.find({"$or": [{"member_ids": owner["_id"]}, {"owner_id": owner["_id"]}], "status": {"$in": ["planning", "active"]}}, {"name": 1})
        out["suggest"] = {"tasks": [{"id": t["_id"], "title": t["title"]} for t in open_tasks], "projects": [{"id": p["_id"], "name": p["name"]} for p in projects]}
    return out


@router.get("/week")
def get_week(start: date | None = None, user_id: str | None = None, user: dict = Depends(ready_user)) -> dict:
    week = monday(start or _today())
    owner = user
    if user_id and user_id != user["_id"]:
        if user_id not in managed_ids(user):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
        owner = get_db().users.find_one({"_id": user_id})
    return week_view(owner, week, user)


class RowIn(BaseModel):
    task_id: str | None = None
    project_id: str | None = None
    label: str = Field(default="", max_length=80)
    hours: dict[date, float]

    @model_validator(mode="after")
    def _v(self) -> "RowIn":
        for d, h in self.hours.items():
            if not 0 <= h <= 24:
                raise ValueError("Each day's hours must be between 0 and 24.")
            self.hours[d] = round(h * 4) / 4
        return self


class WeekIn(BaseModel):
    start: date
    rows: list[RowIn] = Field(max_length=40)


@router.put("/week")
def save_week(body: WeekIn, user: dict = Depends(ready_user)) -> dict:
    """Replace the week's entries with the grid as typed. Nothing in other weeks changes."""
    db = get_db()
    week = monday(body.start)
    _check_open(user["_id"], week)
    days = {(week + timedelta(days=i)) for i in range(7)}
    totals: dict[date, float] = {}
    new = []
    now = datetime.now(timezone.utc)
    for r in body.rows:
        task_id, project_id, title = _resolve_target(user, r.task_id, r.project_id)
        label = title or r.label.strip() or "Other"
        for d, h in r.hours.items():
            if h <= 0:
                continue
            if d not in days:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Every day must be in this week.")
            _check_date(d)
            totals[d] = totals.get(d, 0) + h
            new.append({"_id": uuid.uuid4().hex, "user_id": user["_id"], "date": d.isoformat(), "hours": h, "task_id": task_id,
                        "project_id": project_id, "label": label, "note": "", "created_at": now, "updated_at": now})
    if any(v > 24 for v in totals.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A day can't have more than 24 hours.")
    q = {"user_id": user["_id"], "date": {"$gte": week.isoformat(), "$lte": (week + timedelta(days=6)).isoformat()}}
    touched = {e.get("task_id") for e in db.time_entries.find(q, {"task_id": 1})} | {e["task_id"] for e in new}
    db.time_entries.delete_many(q)
    if new:
        db.time_entries.insert_many(new)
    recount(touched)
    _touch(user["_id"], week)
    return week_view(user, week, user)


class SubmitIn(BaseModel):
    start: date


@router.post("/submit")
def submit(body: SubmitIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    week = monday(body.start)
    if week > monday(_today()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You can submit a week once it has started.")
    sh = _sheet(user["_id"], week)
    if sh["status"] in LOCKED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already {sh['status']}.")
    v = week_view(user, week, user)
    if v["total"] <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Log some time before submitting.")
    short = [d for d in v["days"] if v["expected"][d] > 0 and d <= v["today"] and v["per_day"][d] < v["expected"][d] - 0.01]
    approver = approver_for(user)
    now = datetime.now(timezone.utc)
    db.timesheets.update_one({"_id": sh["_id"]}, {"$set": {"user_id": user["_id"], "week": week.isoformat(), "status": "submitted", "submitted_at": now,
                                                          "total_hours": v["total"], "approver_id": approver["_id"] if approver else None, "note": None,
                                                          "short_days": short}}, upsert=True)
    if approver and approver["_id"] != user["_id"]:
        notify.send(approver["_id"], "timesheet_submitted", f"{user['name']} submitted the timesheet for the week of {week.strftime('%d %b')}",
                    f"{v['total']:g} h of {v['expected_total']:g} h expected" + (f" · {len(short)} day(s) under" if short else ""), "/timesheets?tab=approvals",
                    buttons=[{"id": f"cos_ts_approve:{sh['_id']}", "text": "Approve", "style": "primary"}])
    audit.record("timesheet_submitted", request, actor=user, target=user, detail=f"week of {week.isoformat()}, {v['total']:g} h")
    return week_view(user, week, user) | {"short_days": short}


@router.post("/withdraw")
def withdraw(body: SubmitIn, user: dict = Depends(ready_user)) -> dict:
    week = monday(body.start)
    r = get_db().timesheets.update_one({"_id": f"{user['_id']}:{week.isoformat()}", "status": "submitted"}, {"$set": {"status": "draft"}})
    if not r.modified_count:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted week that isn't decided yet can be withdrawn.")
    return week_view(user, week, user)


@router.get("/approvals")
def approvals(user: dict = Depends(leaders)) -> dict:
    db = get_db()
    ids = list(managed_ids(user))
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": ids}}, {"name": 1})}
    pend = [s for s in db.timesheets.find({"user_id": {"$in": ids}, "status": "submitted"}).sort("week", 1)]
    since = monday(_today()) - timedelta(weeks=4)
    missing = []
    for w in (monday(_today()) - timedelta(weeks=1),):
        done = {s["user_id"] for s in db.timesheets.find({"week": w.isoformat(), "status": {"$in": list(LOCKED)}, "user_id": {"$in": ids}})}
        missing += [{"id": u, "name": n, "week": w.isoformat()} for u, n in names.items() if u not in done]
    recent = list(db.timesheets.find({"user_id": {"$in": ids}, "status": {"$in": ["approved", "rejected"]}, "week": {"$gte": since.isoformat()}}).sort("decided_at", -1).limit(20))
    pub = lambda s: {"id": s["_id"], "user_id": s["user_id"], "name": names.get(s["user_id"], "?"), "week": s["week"], "status": s["status"],  # noqa: E731
                     "total_hours": s.get("total_hours"), "short_days": s.get("short_days", []), "submitted_at": s.get("submitted_at"), "note": s.get("note")}
    return {"pending": [pub(s) for s in pend], "missing_last_week": sorted(missing, key=lambda m: m["name"]), "recent": [pub(s) for s in recent]}


class DecideIn(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


@router.post("/{sheet_id}/decide")
def decide(sheet_id: str, body: DecideIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    sh = db.timesheets.find_one({"_id": sheet_id})
    if not sh or not can_decide(user, sh["user_id"]) or sh["user_id"] == user["_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if sh["status"] != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already {sh['status']}.")
    if not body.approve and len(body.note.strip()) < 3:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say what needs fixing when you send a week back.")
    new = "approved" if body.approve else "rejected"
    db.timesheets.update_one({"_id": sheet_id}, {"$set": {"status": new, "decided_by": user["_id"], "decided_by_name": user["name"],
                                                          "decided_at": datetime.now(timezone.utc), "note": body.note.strip() or None}})
    owner = db.users.find_one({"_id": sh["user_id"]})
    wk = date.fromisoformat(sh["week"]).strftime("%d %b")
    notify.send(sh["user_id"], f"timesheet_{new}", f"{user['name']} {'approved' if body.approve else 'sent back'} your timesheet for the week of {wk}",
                body.note.strip() or None, f"/timesheets?week={sh['week']}")
    audit.record(f"timesheet_{new}", request, actor=user, target=owner, detail=f"week of {sh['week']}")
    return {"id": sheet_id, "status": new, "name": owner["name"] if owner else "", "week": sh["week"]}


@router.post("/{sheet_id}/reopen")
def reopen(sheet_id: str, request: Request, user: dict = Depends(ready_user)) -> dict:
    """An approver can send an approved week back so it can be corrected."""
    db = get_db()
    sh = db.timesheets.find_one({"_id": sheet_id})
    if not sh or not can_decide(user, sh["user_id"]) or sh["user_id"] == user["_id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    db.timesheets.update_one({"_id": sheet_id}, {"$set": {"status": "draft", "note": "Reopened for corrections"}})
    notify.send(sh["user_id"], "timesheet_rejected", f"{user['name']} reopened your timesheet for the week of {sh['week']}", None, f"/timesheets?week={sh['week']}")
    audit.record("timesheet_reopened", request, actor=user, target=db.users.find_one({"_id": sh["user_id"]}), detail=f"week of {sh['week']}")
    return {"id": sheet_id, "status": "draft"}


# ---------------------------------------------------------------- planned vs actual

@router.get("/effort")
def effort(days: int = Query(default=90, ge=7, le=365), project_id: str | None = None, user: dict = Depends(ready_user)) -> dict:
    """Planned (estimates) vs actual (logged) hours. Employees see their own; leads their team; HR everyone."""
    db = get_db()
    ids = ({user["_id"]} | managed_ids(user)) if user["role"] != "employee" else {user["_id"]}
    since = (_today() - timedelta(days=days)).isoformat()
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": list(ids)}}, {"name": 1})}
    q: dict = {"user_id": {"$in": list(ids)}, "date": {"$gte": since}}
    if project_id:
        q["project_id"] = project_id
    entries = list(db.time_entries.find(q, {"user_id": 1, "hours": 1, "task_id": 1, "project_id": 1, "label": 1}))
    by_person: dict[str, dict] = {}
    by_project: dict[str, float] = {}
    for e in entries:
        p = by_person.setdefault(e["user_id"], {"logged_h": 0.0, "task_h": 0.0, "project_h": 0.0, "other_h": 0.0})
        p["logged_h"] += e["hours"]
        p["task_h" if e.get("task_id") else "project_h" if e.get("project_id") else "other_h"] += e["hours"]
        if e.get("project_id"):
            by_project[e["project_id"]] = by_project.get(e["project_id"], 0) + e["hours"]
    # estimate accuracy on finished tasks that have both an estimate and logged time
    tq: dict = {"user_id": {"$in": list(ids)}, "status": "done", "estimate_hours": {"$gt": 0}, "logged_hours": {"$gt": 0}}
    if project_id:
        tq["project_id"] = project_id
    acc: dict[str, list[tuple[float, float]]] = {}
    tasks_out = []
    for t in db.tasks.find(tq).sort("completed_at", -1).limit(300):
        acc.setdefault(t["user_id"], []).append((t["estimate_hours"], t["logged_hours"]))
        if len(tasks_out) < 30:
            tasks_out.append({"title": t["title"], "owner": names.get(t["user_id"]), "estimate_h": t["estimate_hours"], "actual_h": t["logged_hours"],
                              "ratio": round(t["logged_hours"] / t["estimate_hours"], 2)})
    people = []
    for uid, n in sorted(names.items(), key=lambda x: x[1]):
        p = by_person.get(uid, {"logged_h": 0.0, "task_h": 0.0, "project_h": 0.0, "other_h": 0.0})
        pairs = acc.get(uid, [])
        ratio = round(sum(a for _, a in pairs) / sum(e for e, _ in pairs), 2) if pairs else None
        people.append({"id": uid, "name": n, **{k: round(v, 2) for k, v in p.items()}, "finished_with_both": len(pairs), "actual_over_estimate": ratio})
    projects = []
    pq = {"_id": project_id} if project_id else {"$or": [{"owner_id": {"$in": list(ids)}}, {"member_ids": {"$in": list(ids)}}]}
    for pr in db.projects.find(pq, {"name": 1, "key": 1}):
        planned = sum(planning.task_hours(t) for t in db.tasks.find({"project_id": pr["_id"]}))
        logged_all = sum(e["hours"] for e in db.time_entries.find({"project_id": pr["_id"]}, {"hours": 1}))
        projects.append({"id": pr["_id"], "name": pr["name"], "key": pr.get("key"), "planned_h": round(planned, 2), "logged_h": round(logged_all, 2),
                         "logged_window_h": round(by_project.get(pr["_id"], 0), 2)})
    return {"since": since, "people": people, "projects": sorted(projects, key=lambda p: -p["logged_h"]), "tasks": tasks_out}
