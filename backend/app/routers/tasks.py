"""Each person's own tasks: found in email by AI, or added by hand. Only the owner sees the titles."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from .. import planning as _planning
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, ready_user
from ..mailsync import new_task
from ..models import iso

router = APIRouter(prefix="/api", tags=["tasks"], dependencies=[Depends(csrf_guard)])
Priority = Literal["low", "medium", "high"]
OPEN_STATES = ["open", "in_progress", "blocked"]  # every state that isn't done
Kind = Literal["task", "meeting", "deadline", "follow_up", "review", "leave"]
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def today() -> date:
    return datetime.now(ZoneInfo(get_settings().timezone)).date()


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    details: str = Field(default="", max_length=500)
    kind: Kind = "task"
    priority: Priority = "medium"
    due_date: date | None = None
    due_time: str | None = None
    estimate_hours: float | None = Field(default=None, gt=0, le=200)
    skill: str | None = Field(default=None, max_length=40)

    @field_validator("due_time")
    @classmethod
    def _t(cls, v):
        if v in (None, ""):
            return None
        if not _TIME.match(v):
            raise ValueError("Use a time like 14:30.")
        return v


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    details: str | None = Field(default=None, max_length=500)
    kind: Kind | None = None
    priority: Priority | None = None
    due_date: date | None = None
    due_time: str | None = None
    status: Literal["open", "in_progress", "blocked", "done"] | None = None
    note: str | None = Field(default=None, max_length=300)
    clear_due: bool = False
    estimate_hours: float | None = Field(default=None, gt=0, le=200)
    skill: str | None = Field(default=None, max_length=40)

    @field_validator("due_time")
    @classmethod
    def _t(cls, v):
        if v in (None, ""):
            return None
        if not _TIME.match(v):
            raise ValueError("Use a time like 14:30.")
        return v


def public_task(t: dict) -> dict:
    d = today().isoformat()
    due = t.get("due_date")
    return {
        "id": t["_id"], "title": t["title"], "details": t.get("details", ""), "kind": t.get("kind", "task"),
        "priority": t.get("priority", "medium"), "due_date": due, "due_time": t.get("due_time"),
        "status": t["status"], "source": t.get("source", "manual"), "asked_by": t.get("asked_by"),
        "email_id": t.get("email_id"), "email_subject": t.get("email_subject"), "email_from": t.get("email_from"),
        "overdue": t["status"] in OPEN_STATES and bool(due) and due < d,
        "assigned_by": t.get("assigned_by"), "assigned_by_name": t.get("assigned_by_name"),
        "updates": [{"at": iso(u["at"]), "by": u.get("by_name"), "status": u.get("status"), "text": u.get("text")} for u in (t.get("updates") or [])[-10:]],
        "created_at": iso(t.get("created_at")), "completed_at": iso(t.get("completed_at")),
        "automation": t.get("automation"), "project_id": t.get("project_id"), "project_name": t.get("project_name"),
        "jira_key": t.get("jira_key"), "jira_url": t.get("jira_url"), "jira_status": t.get("jira_status"), "jira_sprint": t.get("jira_sprint"),
        "in_google_calendar": bool(t.get("google_event_id")), "calendar_link": t.get("calendar_link"),
        "calendar_conflicts": t.get("calendar_conflicts") or [],
        "estimate_hours": t.get("estimate_hours"), "effort_hours": round(_planning.task_hours(t), 2), "skill": t.get("skill"), "logged_hours": t.get("logged_hours") or 0,
        "handed_over_from": t.get("handed_over_from_name"), "github_pr": t.get("github_pr"),
        "chat": {"source": t["chat_source"], "from": t.get("chat_from"), "where": t.get("chat_where"), "link": t.get("chat_link")} if t.get("chat_source") else None,
    }


@router.get("/tasks")
def list_tasks(state: str = Query(default="open", pattern="^(open|done|all)$"), start: date | None = None, end: date | None = None,
               user: dict = Depends(ready_user)) -> dict:
    filt: dict = {"user_id": user["_id"]}
    if state == "open":
        filt["status"] = {"$in": OPEN_STATES}
    elif state == "done":
        filt["status"] = "done"
    if start or end:
        rng = {}
        if start:
            rng["$gte"] = start.isoformat()
        if end:
            rng["$lte"] = end.isoformat()
        filt["due_date"] = rng
    items = [public_task(t) for t in get_db().tasks.find(filt).limit(1000)]
    items.sort(key=lambda t: (t["status"] == "done", t["due_date"] is None, t["due_date"] or "", t["due_time"] or "99", t["created_at"] or ""))
    return {"items": items, "today": today().isoformat()}


@router.post("/tasks", status_code=201)
def create_task(body: TaskIn, user: dict = Depends(ready_user)) -> dict:
    data = body.model_dump()
    data["due_date"] = body.due_date.isoformat() if body.due_date else None
    if not data["due_date"]:
        data["due_time"] = None
    doc = new_task(user["_id"], data, source="manual")
    get_db().tasks.insert_one(doc)
    from .. import calsync
    calsync.push_task_if_enabled(user["_id"], doc)
    return public_task(get_db().tasks.find_one({"_id": doc["_id"]}))


@router.patch("/tasks/{task_id}")
def update_task(task_id: str, body: TaskPatch, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    t = db.tasks.find_one({"_id": task_id, "user_id": user["_id"]})
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    planning_only = body.model_fields_set <= {"estimate_hours", "skill"} and bool(body.model_fields_set)
    if planning_only:  # anyone may size their own work, whatever it came from (paper Eq. 1: h^ and k)
        upd = {"updated_at": datetime.now(timezone.utc)}
        if "estimate_hours" in body.model_fields_set:
            upd["estimate_hours"] = body.estimate_hours
        if "skill" in body.model_fields_set:
            upd["skill"] = (body.skill or "").strip().lower() or None
        db.tasks.update_one({"_id": task_id}, {"$set": upd})
        return {"task": public_task(db.tasks.find_one({"_id": task_id}))}
    if t.get("source") == "jira":
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"This comes from Jira ({t.get('jira_key')}). Change it in Jira; it updates here within 15 minutes.")
    if t.get("project_id") and (body.title or body.details is not None or body.kind or body.priority or body.due_date or body.clear_due or "due_time" in body.model_fields_set):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"This task belongs to the project {t.get('project_name')}. Change it on the project board.")
    delegated = bool(t.get("assigned_by")) and t["assigned_by"] != user["_id"]
    if delegated and (body.title or body.details is not None or body.kind or body.priority or body.due_date or body.clear_due or "due_time" in body.model_fields_set):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{t.get('assigned_by_name') or 'Whoever assigned this'} set this task. Ask them to change it, or add an update.")
    if body.status == "blocked" and len((body.note or "").strip()) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say what is blocking it.")
    upd: dict = {"updated_at": datetime.now(timezone.utc)}
    if "estimate_hours" in body.model_fields_set:
        upd["estimate_hours"] = body.estimate_hours
    if "skill" in body.model_fields_set:
        upd["skill"] = (body.skill or "").strip().lower() or None
    for k in ("title", "details", "kind", "priority"):
        v = getattr(body, k)
        if v is not None:
            upd[k] = v.strip() if isinstance(v, str) else v
    if body.clear_due:
        upd["due_date"] = None
        upd["due_time"] = None
    else:
        if body.due_date is not None:
            upd["due_date"] = body.due_date.isoformat()
        if "due_time" in body.model_fields_set:
            upd["due_time"] = body.due_time
    if body.status:
        upd["status"] = body.status
        upd["completed_at"] = datetime.now(timezone.utc) if body.status == "done" else None
        if t.get("project_id"):
            upd["board_column"] = {"done": "done", "open": "todo"}.get(body.status, "in_progress")
    push: dict = {}
    if t.get("assigned_by") and ((body.status and body.status != t["status"]) or (body.note or "").strip()):
        upd["last_update_at"] = datetime.now(timezone.utc)
        push = {"$push": {"updates": {"at": datetime.now(timezone.utc), "by": user["_id"], "by_name": user["name"],
                                      "status": body.status if body.status != t["status"] else None, "text": (body.note or "").strip() or None}}}
    db.tasks.update_one({"_id": task_id}, {"$set": upd, **push})
    if push and delegated:
        from .. import notify
        word = {"in_progress": "started", "blocked": "is blocked on", "done": "finished", "open": "reopened"}.get(body.status or "", "updated")
        notify.send(t["assigned_by"], "task_update", f"{user['name']} {word} \u201c{t['title']}\u201d",
                    (body.note or "").strip() or None, "/delegate")
    t = db.tasks.find_one({"_id": task_id})
    if t.get("google_event_id"):  # keep the Google Calendar copy in step
        from .. import calsync
        if not t.get("due_date"):
            calsync.remove_task_event(user["_id"], t)
        else:
            calsync.push_task(user["_id"], t, force=True)
        t = db.tasks.find_one({"_id": task_id})
    return public_task(t)


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    t = db.tasks.find_one({"_id": task_id, "user_id": user["_id"]})
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    if t.get("assigned_by") and t["assigned_by"] != user["_id"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This task was assigned to you, so only the person who assigned it can remove it.")
    if t.get("source") == "jira":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This comes from Jira. Close or reassign it in Jira.")
    if t.get("project_id"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"This task belongs to the project {t.get('project_name')}. Remove it on the project board.")
    if t.get("google_event_id"):
        from .. import calsync
        calsync.remove_task_event(user["_id"], t)
    db.tasks.delete_one({"_id": task_id})
    return {"ok": True}


def task_counts(db, user_ids: list[str]) -> dict[str, dict]:
    """Open / overdue / due-this-week counts per person. Counts only, never titles."""
    d = today()
    week_end = date.fromordinal(d.toordinal() + 6).isoformat()
    ds = d.isoformat()
    out = {u: {"open": 0, "overdue": 0, "due_today": 0, "due_week": 0, "done_7d": 0} for u in user_ids}
    week_ago = datetime.now(timezone.utc).timestamp() - 7 * 86400
    for t in db.tasks.find({"user_id": {"$in": user_ids}}, {"user_id": 1, "status": 1, "due_date": 1, "completed_at": 1}):
        c = out[t["user_id"]]
        due = t.get("due_date")
        if t["status"] in OPEN_STATES:
            c["open"] += 1
            if due and due < ds:
                c["overdue"] += 1
            elif due == ds:
                c["due_today"] += 1
            if due and ds <= due <= week_end:
                c["due_week"] += 1
        elif t.get("completed_at") and t["completed_at"].timestamp() >= week_ago:
            c["done_7d"] += 1
    return out
