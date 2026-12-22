"""One calendar: your tasks, your Google Calendar events, leave and holidays."""
from __future__ import annotations

import threading
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from .. import calsync, google
from ..db import get_db
from ..deps import csrf_guard, ready_user
from .leave import LEAVE_LABEL, managed_ids, visible_ids
from .tasks import public_task, today

router = APIRouter(prefix="/api", tags=["calendar"], dependencies=[Depends(csrf_guard)])


@router.get("/calendar")
def calendar(start: date, end: date, team: bool = True, user: dict = Depends(ready_user)) -> dict:
    if end < start or (end - start).days > 62:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Ask for at most 62 days at a time.")
    db = get_db()
    s, e = start.isoformat(), end.isoformat()
    me = user["_id"]
    names = {u["_id"]: u["name"] for u in db.users.find({}, {"name": 1})}
    tasks = [public_task(t) for t in db.tasks.find({"user_id": me, "due_date": {"$gte": s, "$lte": e}})]
    events = [{"id": ev["_id"], "title": ev["title"], "start_date": ev["start_date"], "end_date": ev["end_date"],
               "start_time": ev["start_time"], "end_time": ev["end_time"], "all_day": ev["all_day"], "location": ev.get("location"),
               "link": ev.get("link"), "meet": ev.get("meet"), "busy": ev.get("busy", True)}
              for ev in db.calendar_events.find({"user_id": me, "start_date": {"$lte": e}, "end_date": {"$gte": s},
                                                 "created_by_app": None}).sort([("start_date", 1), ("start_time", 1)])]
    managed = managed_ids(user)
    ids = [me] + (list(visible_ids(user)) if team else [])
    leaves = []
    for lv in db.leaves.find({"user_id": {"$in": ids}, "status": {"$in": ["approved", "pending"]},
                              "start_date": {"$lte": e}, "end_date": {"$gte": s}}):
        if lv["status"] == "pending" and lv["user_id"] != me and lv["user_id"] not in managed:
            continue  # colleagues only see approved leave
        leaves.append({"id": lv["_id"], "user_id": lv["user_id"], "name": names.get(lv["user_id"], "—"), "mine": lv["user_id"] == me,
                       "type": lv["type"], "type_label": LEAVE_LABEL.get(lv["type"], "Leave"), "start_date": lv["start_date"],
                       "end_date": lv["end_date"], "half_day": lv.get("half_day", False), "status": lv["status"]})
    holidays = [{"id": h["_id"], "date": h["date"], "name": h["name"], "optional": h.get("optional", False)}
                for h in db.holidays.find({"date": {"$gte": s, "$lte": e}}).sort("date", 1)]
    from .meetings import meetings_between
    meetings = meetings_between(me, s, e)
    booked = {(m["date"], m["start"], m["title"]) for m in meetings}
    events = [ev for ev in events if (ev["start_date"], ev["start_time"], ev["title"]) not in booked]  # the Google copy of an invite
    acct = db.gmail_accounts.find_one({"user_id": me})
    cal_on = bool(acct) and google.CALENDAR_SCOPE in acct.get("scopes", [])
    return {"today": today().isoformat(), "tasks": tasks, "events": events, "leaves": leaves, "holidays": holidays, "meetings": meetings,
            "google": {"connected": cal_on, "synced_at": acct["cal_synced_at"].isoformat() if cal_on and acct.get("cal_synced_at") else None,
                       "error": acct.get("cal_error") if cal_on else None, "push_tasks": bool(acct and acct.get("push_tasks")),
                       "push_leave": bool(acct and acct.get("push_leave", True)), "google_account": bool(acct)}}


@router.post("/calendar/sync")
def sync_now(user: dict = Depends(ready_user)) -> dict:
    r = calsync.sync_calendar(user["_id"])
    if r.get("error"):
        raise HTTPException(status.HTTP_409_CONFLICT, r["error"])
    return r


class Settings(BaseModel):
    push_tasks: bool | None = None
    push_leave: bool | None = None


@router.post("/calendar/settings")
def settings(body: Settings, user: dict = Depends(ready_user)) -> dict:
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    r = get_db().gmail_accounts.update_one({"user_id": user["_id"]}, {"$set": upd})
    if not r.matched_count:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Google first.")
    return {"ok": True, **upd}


class PushIn(BaseModel):
    force: bool = False


@router.post("/tasks/{task_id}/calendar")
def add_task_to_calendar(task_id: str, body: PushIn, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    t = db.tasks.find_one({"_id": task_id, "user_id": user["_id"]})
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    r = calsync.push_task(user["_id"], t, force=body.force)
    if r.get("error"):
        raise HTTPException(status.HTTP_409_CONFLICT, r["error"])
    if r.get("added") or r.get("updated"):
        threading.Thread(target=calsync.sync_calendar, args=(user["_id"],), daemon=True).start()
    return {**r, "task": public_task(db.tasks.find_one({"_id": task_id}))}


@router.delete("/tasks/{task_id}/calendar")
def remove_task_from_calendar(task_id: str, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    t = db.tasks.find_one({"_id": task_id, "user_id": user["_id"]})
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    r = calsync.remove_task_event(user["_id"], t)
    if r.get("error"):
        raise HTTPException(status.HTTP_409_CONFLICT, r["error"])
    return {"task": public_task(db.tasks.find_one({"_id": task_id}))}


def who_is_away(user: dict, days: int = 7) -> list[dict]:
    """Approved leave in the next few days among the people this person works with."""
    db = get_db()
    d0 = today()
    end = (d0 + timedelta(days=days - 1)).isoformat()
    ids = list(visible_ids(user))
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": ids}}, {"name": 1})}
    return [{"name": names.get(lv["user_id"], "—"), "type_label": LEAVE_LABEL.get(lv["type"], "Leave"), "start_date": lv["start_date"],
             "end_date": lv["end_date"], "half_day": lv.get("half_day", False), "today": lv["start_date"] <= d0.isoformat() <= lv["end_date"]}
            for lv in db.leaves.find({"user_id": {"$in": ids}, "status": "approved", "start_date": {"$lte": end},
                                      "end_date": {"$gte": d0.isoformat()}}).sort("start_date", 1)]
