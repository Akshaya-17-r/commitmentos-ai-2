"""Leave requests with approval, and the organisation's holiday list."""
from __future__ import annotations

import logging

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator

from .. import audit, calsync, notify
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from ..models import iso
from .tasks import today

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["leave"], dependencies=[Depends(csrf_guard)])
LeaveType = Literal["casual", "sick", "earned", "wfh", "comp_off", "unpaid", "other"]
LEAVE_LABEL = calsync.LEAVE_LABEL


# ---- who manages whom ------------------------------------------------------

def managed_ids(user: dict) -> set[str]:
    """People whose leave this person may approve (never themself)."""
    db = get_db()
    me = user["_id"]
    if user["role"] == "hr":
        ids = {u["_id"] for u in db.users.find({}, {"_id": 1})}
    elif user["role"] == "manager":
        tls = [u["_id"] for u in db.users.find({"manager_id": me}, {"_id": 1})]
        ids = set(tls) | {u["_id"] for u in db.users.find({"team_lead_id": {"$in": tls}}, {"_id": 1})}
    elif user["role"] == "team_lead":
        ids = {u["_id"] for u in db.users.find({"team_lead_id": me}, {"_id": 1})}
    else:
        ids = set()
    ids.discard(me)
    return ids


def can_decide(actor: dict, owner_id: str) -> bool:
    if owner_id != actor["_id"]:
        return owner_id in managed_ids(actor)
    # HR may approve their own leave only when no other HR or manager of theirs exists
    if actor["role"] != "hr":
        return False
    db = get_db()
    others = db.users.count_documents({"role": "hr", "active": True, "_id": {"$ne": actor["_id"]}})
    return others == 0 and not actor.get("manager_id")


def approver_for(owner: dict) -> dict | None:
    db = get_db()
    for key in ("team_lead_id", "manager_id"):
        if owner.get(key):
            u = db.users.find_one({"_id": owner[key], "active": True})
            if u:
                return u
    return db.users.find_one({"role": "hr", "active": True, "_id": {"$ne": owner["_id"]}}, sort=[("created_at", 1)])


def visible_ids(user: dict) -> set[str]:
    """Whose leave appears on this person's team calendar."""
    from .users import scope_filter
    return {u["_id"] for u in get_db().users.find({**scope_filter(user), "active": True}, {"_id": 1})} - {user["_id"]}


# ---- working days ----------------------------------------------------------

def holiday_dates(start: str, end: str) -> set[str]:
    return {h["date"] for h in get_db().holidays.find({"date": {"$gte": start, "$lte": end}, "optional": {"$ne": True}}, {"date": 1})}


def working_days(start: date, end: date, half: bool = False) -> float:
    hol = holiday_dates(start.isoformat(), end.isoformat())
    n = sum(1 for i in range((end - start).days + 1)
            if (d := start + timedelta(days=i)).weekday() < 5 and d.isoformat() not in hol)
    return 0.5 if half and n == 1 else float(n)


# ---- leave -----------------------------------------------------------------

class LeaveIn(BaseModel):
    type: LeaveType
    start_date: date
    end_date: date
    half_day: bool = False
    reason: str = Field(min_length=2, max_length=300)

    @model_validator(mode="after")
    def _check(self):
        if self.end_date < self.start_date:
            raise ValueError("The end date is before the start date.")
        if (self.end_date - self.start_date).days > 60:
            raise ValueError("Apply for at most 60 days at a time.")
        if self.half_day and self.end_date != self.start_date:
            raise ValueError("A half day must start and end on the same day.")
        return self


class DecideIn(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


def public_leave(lv: dict, names: dict[str, str], viewer: dict, show_reason: bool) -> dict:
    return {
        "id": lv["_id"], "user_id": lv["user_id"], "name": names.get(lv["user_id"], "—"), "type": lv["type"],
        "type_label": LEAVE_LABEL.get(lv["type"], "Leave"), "start_date": lv["start_date"], "end_date": lv["end_date"],
        "half_day": lv.get("half_day", False), "days": lv["days"], "status": lv["status"],
        "reason": lv["reason"] if show_reason else None,
        "approver_name": names.get(lv.get("approver_id") or "", None), "decided_by_name": names.get(lv.get("decided_by") or "", None),
        "decided_at": iso(lv.get("decided_at")), "note": lv.get("note") if show_reason else None, "created_at": iso(lv.get("created_at")),
        "mine": lv["user_id"] == viewer["_id"], "in_google_calendar": bool(lv.get("google_event_id")),
    }


def _names() -> dict[str, str]:
    return {u["_id"]: u["name"] for u in get_db().users.find({}, {"name": 1})}


@router.post("/leaves", status_code=201)
def apply_leave(body: LeaveIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    s, e = body.start_date.isoformat(), body.end_date.isoformat()
    if body.start_date < today() - timedelta(days=30):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Leave more than 30 days in the past can't be applied for here. Ask HR.")
    if db.leaves.find_one({"user_id": user["_id"], "status": {"$in": ["pending", "approved"]}, "start_date": {"$lte": e}, "end_date": {"$gte": s}}):
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have leave on some of these days.")
    days = working_days(body.start_date, body.end_date, body.half_day)
    if days == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "These dates are all weekends or holidays.")
    approver = approver_for(user)
    now = datetime.now(timezone.utc)
    doc = {"_id": uuid.uuid4().hex, "user_id": user["_id"], "type": body.type, "start_date": s, "end_date": e,
           "half_day": body.half_day, "days": days, "reason": body.reason.strip(), "status": "pending",
           "approver_id": approver["_id"] if approver else None, "created_at": now, "updated_at": now}
    db.leaves.insert_one(doc)
    audit.record("leave_requested", request, actor=user, target=user, detail=f"{LEAVE_LABEL[body.type]}, {s} to {e}")
    if approver and approver["_id"] != user["_id"]:
        notify.send(approver["_id"], "leave_request", f"{user['name']} asked for {LEAVE_LABEL[body.type].lower()}",
                    f"{s} to {e} · {days:g} day{'s' if days != 1 else ''}", "/leave",
                    buttons=[{"id": f"cos_leave_approve:{doc['_id']}", "text": "Approve", "style": "primary"},
                             {"id": f"cos_leave_decline:{doc['_id']}", "text": "Decline", "style": "danger"}])
    return public_leave(doc, _names(), user, True)


@router.get("/leaves")
def list_leaves(view: str = Query(default="mine", pattern="^(mine|approvals|team)$"), year: int | None = None,
                user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    names = _names()
    if view == "mine":
        filt: dict = {"user_id": user["_id"]}
    elif view == "approvals":
        ids = list(managed_ids(user))
        if can_decide(user, user["_id"]):
            ids.append(user["_id"])
        filt = {"user_id": {"$in": ids}, "status": "pending"}
    else:
        filt = {"user_id": {"$in": list(visible_ids(user))}, "status": {"$in": ["approved", "pending"]}}
    if year:
        filt["start_date"] = {"$lte": f"{year}-12-31"}
        filt["end_date"] = {"$gte": f"{year}-01-01"}
    managed = managed_ids(user)
    rows = db.leaves.find(filt).sort("start_date", -1 if view == "mine" else 1).limit(500)
    items = [public_leave(lv, names, user, lv["user_id"] == user["_id"] or lv["user_id"] in managed) for lv in rows]
    if view == "team":  # colleagues who aren't yours to approve see approved leave only
        items = [i for i in items if i["status"] == "approved" or i["user_id"] in managed]
    out: dict = {"items": items}
    if view == "mine":
        y = year or today().year
        taken: dict[str, float] = {}
        for lv in db.leaves.find({"user_id": user["_id"], "status": "approved", "start_date": {"$gte": f"{y}-01-01", "$lte": f"{y}-12-31"}}):
            taken[lv["type"]] = taken.get(lv["type"], 0) + lv["days"]
        out["taken"] = [{"type": k, "label": LEAVE_LABEL[k], "days": v} for k, v in taken.items()]
        out["approver"] = (approver_for(user) or {}).get("name")
    return out


@router.post("/leaves/{leave_id}/decide")
def decide(leave_id: str, body: DecideIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    lv = db.leaves.find_one({"_id": leave_id})
    if not lv or not can_decide(user, lv["user_id"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Leave request not found.")
    if lv["status"] != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request was already {lv['status']}.")
    if not body.approve and len(body.note.strip()) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Say briefly why, so they know what to change.")
    new = "approved" if body.approve else "rejected"
    db.leaves.update_one({"_id": leave_id}, {"$set": {"status": new, "decided_by": user["_id"], "decided_at": datetime.now(timezone.utc),
                                                      "note": body.note.strip() or None, "updated_at": datetime.now(timezone.utc)}})
    owner = db.users.find_one({"_id": lv["user_id"]})
    audit.record(f"leave_{new}", request, actor=user, target=owner, detail=f"{lv['start_date']} to {lv['end_date']}")
    lv = db.leaves.find_one({"_id": leave_id})
    if lv["user_id"] != user["_id"]:
        notify.send(lv["user_id"], f"leave_{new}", f"{user['name']} {'approved' if new == 'approved' else 'declined'} your {LEAVE_LABEL.get(lv['type'], 'leave').lower()}",
                    body.note.strip() or f"{lv['start_date']} to {lv['end_date']}", "/leave")
    if new == "approved":
        calsync.push_leave(lv["user_id"], lv)
        from .planning import propose_handover  # Algorithm 1: proposals only, the approver decides each one
        try:
            propose_handover(lv, user)
        except Exception:  # never let planning stop a leave decision
            log.exception("handover planning failed for leave %s", leave_id)
    return public_leave(db.leaves.find_one({"_id": leave_id}), _names(), user, True)


@router.post("/leaves/{leave_id}/cancel")
def cancel(leave_id: str, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    lv = db.leaves.find_one({"_id": leave_id, "user_id": user["_id"]})
    if not lv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Leave request not found.")
    if lv["status"] not in ("pending", "approved"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only pending or approved leave can be cancelled.")
    if lv["status"] == "approved" and lv["end_date"] < today().isoformat():
        raise HTTPException(status.HTTP_409_CONFLICT, "This leave is already over. Ask HR to change it.")
    db.leaves.update_one({"_id": leave_id}, {"$set": {"status": "cancelled", "updated_at": datetime.now(timezone.utc)}})
    calsync.remove_leave(user["_id"], lv)
    audit.record("leave_cancelled", request, actor=user, target=user, detail=f"{lv['start_date']} to {lv['end_date']}")
    return {"ok": True}


# ---- holidays --------------------------------------------------------------

class HolidayIn(BaseModel):
    date: date
    name: str = Field(min_length=2, max_length=80)
    optional: bool = False


def public_holiday(h: dict) -> dict:
    d = date.fromisoformat(h["date"])
    return {"id": h["_id"], "date": h["date"], "name": h["name"], "optional": h.get("optional", False), "weekday": d.strftime("%A")}


@router.get("/holidays")
def list_holidays(year: int | None = None, user: dict = Depends(ready_user)) -> dict:
    y = year or today().year
    rows = get_db().holidays.find({"date": {"$gte": f"{y}-01-01", "$lte": f"{y}-12-31"}}).sort("date", 1)
    return {"year": y, "items": [public_holiday(h) for h in rows]}


@router.post("/holidays", status_code=201)
def add_holiday(body: HolidayIn, request: Request, user: dict = Depends(require_roles("hr"))) -> dict:
    db = get_db()
    if db.holidays.find_one({"date": body.date.isoformat()}):
        raise HTTPException(status.HTTP_409_CONFLICT, "There is already a holiday on that date.")
    doc = {"_id": uuid.uuid4().hex, "date": body.date.isoformat(), "name": body.name.strip(), "optional": body.optional,
           "source": "manual", "created_by": user["_id"], "created_at": datetime.now(timezone.utc)}
    db.holidays.insert_one(doc)
    audit.record("holiday_added", request, actor=user, detail=f"{doc['name']} on {doc['date']}")
    return public_holiday(doc)


@router.delete("/holidays/{holiday_id}")
def delete_holiday(holiday_id: str, request: Request, user: dict = Depends(require_roles("hr"))) -> dict:
    h = get_db().holidays.find_one_and_delete({"_id": holiday_id})
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Holiday not found.")
    audit.record("holiday_removed", request, actor=user, detail=f"{h['name']} on {h['date']}")
    return {"ok": True}
