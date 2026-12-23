"""Phase 11: the paper's planning core in the app — team load, who should take a task, my plan,
skills, the evaluation measures, and leave-aware handover that always waits for approval."""
from __future__ import annotations

import math
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from .. import audit, notify, planning
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from .leave import managed_ids
from .tasks import OPEN_STATES

router = APIRouter(prefix="/api/planning", tags=["planning"], dependencies=[Depends(csrf_guard)])
leaders = require_roles("team_lead", "manager", "hr")


def _today() -> date:
    return date.fromisoformat(planning.today_str())


def _team(user: dict) -> list[dict]:
    ids = managed_ids(user) - {user["_id"]}
    return list(get_db().users.find({"_id": {"$in": list(ids)}, "active": True}).sort("name", 1))


def _num(x: float) -> float | None:
    return None if not math.isfinite(x) else round(x, 2)


# ---------------------------------------------------------------- team load (Eq. 2-3, 5) and measures (Eq. 6)

@router.get("/team")
def team(days: int = Query(default=10, ge=1, le=60), user: dict = Depends(leaders)) -> dict:
    """Capacity and load for each person you manage. Hours only, never event titles."""
    people = _team(user)
    start = _today()
    end = start + timedelta(days=days - 1)
    st = planning.team_state(people, start, end)
    rows = [{"id": uid, "name": s["user"]["name"], "designation": s["user"].get("designation"),
             "cap_h": s["cap"], "open_h": s["open_h"], "meeting_h": s["meeting_h"], "leave_h": s["leave_h"],
             "load": _num(s["load"]), "A": round(s["A"], 2), "C": round(s["C"], 2), "P": round(s["P"], 2),
             "on_time": s["on_time"], "done": s["done"], "overloaded": s["load"] > 1,
             "skills": s["user"].get("skills") or {}} for uid, s in st.items()]
    from .extras import burnout  # Phase 19
    flags = burnout(list(st), {uid: s["load"] for uid, s in st.items() if math.isfinite(s["load"])})
    for r in rows:
        r["burnout"] = flags.get(r["id"])
    rows.sort(key=lambda r: -(r["load"] if r["load"] is not None else 99))
    return {"window": {"start": start.isoformat(), "end": end.isoformat(), "workdays": next(iter(st.values()))["workdays"] if st else 0,
                       "hours_per_day": planning.hours_per_day()},
            "weights": dict(zip("KACP", planning.weights())), "items": rows, "measures": measures(people)}


def measures(people: list[dict]) -> dict:
    """The paper's evaluation measures on this team's real work: miss rate and mean lateness over the
    last 90 days, overload share and spread of load over the next five working days."""
    uids = [u["_id"] for u in people]
    hist = planning.history(uids)
    pairs = [p for h in hist.values() for p in h["pairs"]]
    start = _today()
    st5 = planning.team_state(people, start, start + timedelta(days=6))
    loads = [s["load"] for s in st5.values()]
    over = [1 for x in loads if x > 1]
    return {"finished_90d": len(pairs), "miss_rate": _r(planning.miss_rate(pairs)), "mean_lateness_days": _r(planning.mean_lateness(pairs)),
            "overload_share": _r(len(over) / len(loads)) if loads else None, "load_cv": _r(planning.coeff_variation(loads))}


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


# ---------------------------------------------------------------- who should take this (Eq. 4)

class RecommendIn(BaseModel):
    skill: str | None = Field(default=None, max_length=40)
    estimate_hours: float | None = Field(default=None, gt=0, le=200)
    due_date: date | None = None
    project_id: str | None = None


@router.post("/recommend")
def recommend(body: RecommendIn, user: dict = Depends(leaders)) -> dict:
    people = _team(user)
    if body.project_id:
        p = get_db().projects.find_one({"_id": body.project_id})
        if p:
            allowed = set(p.get("member_ids", [])) | {p["owner_id"]}
            people = [u for u in people if u["_id"] in allowed] or [u for u in get_db().users.find({"_id": {"$in": list(allowed)}, "active": True})]
    if not people:
        return {"items": [], "message": "There's no one in your team to suggest yet."}
    rows = planning.rank(people, (body.skill or "").strip().lower() or None, body.due_date)
    est = body.estimate_hours or get_settings().default_task_hours
    for r in rows:
        r["fits"] = r["cap_h"] - r["open_h"] - r["meeting_h"] >= est
    return {"items": rows[:8], "weights": dict(zip("KACP", planning.weights())), "estimate_hours": est}


# ---------------------------------------------------------------- my plan (Sec. IV-E planner)

@router.get("/my-plan")
def my_plan(days: int = Query(default=10, ge=1, le=30), user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    start = _today()
    end = start + timedelta(days=days - 1)
    free = planning.free_intervals(user["_id"], start, end)
    zone = planning.tz()
    tasks = list(db.tasks.find({"user_id": user["_id"], "status": {"$in": OPEN_STATES}}))
    plan_tasks = []
    for t in tasks:
        dl = None
        if t.get("due_date"):
            tm = t.get("due_time") or get_settings().work_end
            dl = datetime.fromisoformat(f"{t['due_date']}T{tm}").replace(tzinfo=zone)
        plan_tasks.append(planning.PlanTask(t["_id"], planning.remaining_hours(t), dl, t["title"]))
    now = datetime.now(zone)
    now = (now + timedelta(minutes=(15 - now.minute % 15) % 15)).replace(second=0, microsecond=0)  # start on a quarter hour
    res = planning.schedule(plan_tasks, free, now=now, daily_cap_h=get_settings().daily_focus_cap_hours, tz=zone)
    merged: list[planning.Block] = []
    for b in res.blocks:  # back-to-back blocks of the same task read as one
        if merged and merged[-1].task_id == b.task_id and merged[-1].end == b.start:
            merged[-1] = planning.Block(b.task_id, merged[-1].start, b.end)
        else:
            merged.append(b)
    by_id = {t["_id"]: t for t in tasks}
    st = planning.team_state([user], start, end)[user["_id"]]
    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "capacity": {"cap_h": st["cap"], "open_h": st["open_h"], "meeting_h": st["meeting_h"], "leave_h": st["leave_h"],
                     "load": _num(st["load"]), "free_h": round(sum(f.hours for f in free), 2),
                     "required_h": res.required_hours, "daily_cap_h": get_settings().daily_focus_cap_hours},
        "blocks": [{"task_id": b.task_id, "title": by_id[b.task_id]["title"], "start": b.start.astimezone(zone).isoformat(),
                    "end": b.end.astimezone(zone).isoformat(), "at_risk": b.task_id in res.at_risk} for b in merged],
        "at_risk": [{"id": i, "title": by_id[i]["title"], "due_date": by_id[i].get("due_date"), "short_h": res.unscheduled_hours.get(i, 0)}
                    for i in res.at_risk],
        "tasks": [{"id": t["_id"], "title": t["title"], "hours": round(planning.remaining_hours(t), 2), "estimated": bool(t.get("estimate_hours")),
                   "due_date": t.get("due_date"), "source": t.get("source")} for t in tasks],
    }


# ---------------------------------------------------------------- skills (K in Eq. 4)

class SkillsIn(BaseModel):
    skills: dict[str, float]

    @field_validator("skills")
    @classmethod
    def _v(cls, v: dict[str, float]) -> dict[str, float]:
        if len(v) > 20:
            raise ValueError("Up to 20 skills.")
        out = {}
        for k, x in v.items():
            name = k.strip().lower()
            if not (1 <= len(name) <= 40):
                raise ValueError("Skill names are 1 to 40 characters.")
            if not 0 <= x <= 1:
                raise ValueError("Each skill level is between 0 and 1.")
            out[name] = round(float(x), 2)
        return out


@router.get("/skills")
def skill_names(user: dict = Depends(ready_user)) -> dict:
    names: set[str] = set()
    for u in get_db().users.find({"skills": {"$exists": True}}, {"skills": 1}):
        names |= set((u.get("skills") or {}).keys())
    return {"items": sorted(names), "mine": user.get("skills") or {}}


@router.put("/skills/{user_id}")
def set_skills(user_id: str, body: SkillsIn, request: Request, user: dict = Depends(leaders)) -> dict:
    db = get_db()
    if user_id not in managed_ids(user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "You can set skills only for people you manage.")
    person = db.users.find_one({"_id": user_id})
    db.users.update_one({"_id": user_id}, {"$set": {"skills": body.skills, "skills_updated_by": user["_id"]}})
    audit.record("skills_updated", request, actor=user, target=person, detail=", ".join(f"{k} {v}" for k, v in body.skills.items())[:200])
    return {"skills": body.skills}


# ---------------------------------------------------------------- leave-aware handover (Algorithm 1)

def propose_handover(leave: dict, approver: dict) -> int:
    """Run when leave is approved. Proposes, never moves: every move waits for the approver."""
    s = get_settings()
    if not s.handover_enabled:
        return 0
    db = get_db()
    person = db.users.find_one({"_id": leave["user_id"]})
    if not person:
        return 0
    t0 = _today()
    a, b = date.fromisoformat(leave["start_date"]), date.fromisoformat(leave["end_date"])
    if b < t0:
        return 0
    free_h = sum(i.hours for i in planning.free_intervals(person["_id"], t0, a - timedelta(days=1))) if a > t0 else 0.0
    items = []
    for t in db.tasks.find({"user_id": person["_id"], "status": {"$in": OPEN_STATES}}):
        items.append({"task": t, "hours": planning.remaining_hours(t), "due": date.fromisoformat(t["due_date"]) if t.get("due_date") else None})
    items.sort(key=lambda c: (c["due"] or date.max, c["task"]["_id"]))
    affected = planning.handover_candidates(free_h, items, b)
    if not affected:
        return 0
    team = [u for u in _team(approver) if u["_id"] != person["_id"]]
    if approver["role"] == "hr" and person.get("team_lead_id"):
        same = [u for u in team if u.get("team_lead_id") == person["team_lead_id"] or u["_id"] == person["team_lead_id"]]
        team = same or team
    made = 0
    db.handovers.delete_many({"leave_id": leave["_id"], "status": "pending"})
    for c in affected:
        t = c["task"]
        pool = team
        if t.get("project_id"):
            p = db.projects.find_one({"_id": t["project_id"]}) or {}
            allowed = set(p.get("member_ids", [])) | {p.get("owner_id")}
            pool = [u for u in team if u["_id"] in allowed] or team
        best = next((r for r in planning.rank(pool, t.get("skill"), c["due"]) if not r["away_on_due"]), None) if pool else None
        db.handovers.insert_one({
            "_id": uuid.uuid4().hex, "leave_id": leave["_id"], "from_id": person["_id"], "from_name": person["name"],
            "approver_id": approver["_id"], "task_id": t["_id"], "task_title": t["title"], "source": t.get("source"),
            "jira_key": t.get("jira_key"), "due_date": t.get("due_date"), "hours": round(c["hours"], 2),
            "to_id": best["id"] if best else None, "to_name": best["name"] if best else None,
            "score": best["score"] if best else None, "why": best["why"] if best else "No one free in your team.",
            "status": "pending", "created_at": datetime.now(timezone.utc),
            "leave": {"start": leave["start_date"], "end": leave["end_date"]},
        })
        made += 1
    notify.send(approver["_id"], "handover", f"{made} of {person['name']}'s tasks may need someone else while they're away",
                f"Leave {leave['start_date']} to {leave['end_date']}. Nothing moves until you approve each one.", "/planning", key=f"handover:{leave['_id']}")
    return made


def _public_handover(h: dict) -> dict:
    return {"id": h["_id"], "from_name": h["from_name"], "task_id": h["task_id"], "task_title": h["task_title"], "source": h.get("source"),
            "jira_key": h.get("jira_key"), "due_date": h.get("due_date"), "hours": h["hours"], "to_id": h.get("to_id"),
            "to_name": h.get("to_name"), "score": h.get("score"), "why": h.get("why"), "status": h["status"], "leave": h["leave"],
            "decided_note": h.get("decided_note")}


@router.get("/handovers")
def handovers(user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    mine = list(db.handovers.find({"approver_id": user["_id"], "status": "pending"}).sort("due_date", 1))
    about_me = list(db.handovers.find({"from_id": user["_id"]}).sort("created_at", -1).limit(20))
    return {"to_decide": [_public_handover(h) for h in mine], "about_me": [_public_handover(h) for h in about_me]}


class HandoverDecideIn(BaseModel):
    approve: bool
    to_id: str | None = None


@router.post("/handovers/{hid}")
def decide_handover(hid: str, body: HandoverDecideIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    h = db.handovers.find_one({"_id": hid, "approver_id": user["_id"]})
    if not h:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if h["status"] != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already {h['status']}.")
    now = datetime.now(timezone.utc)
    if not body.approve:
        db.handovers.update_one({"_id": hid}, {"$set": {"status": "kept", "decided_at": now}})
        return {"handover": _public_handover(db.handovers.find_one({"_id": hid}))}
    t = db.tasks.find_one({"_id": h["task_id"]})
    if not t or t["status"] not in OPEN_STATES or t["user_id"] != h["from_id"]:
        db.handovers.update_one({"_id": hid}, {"$set": {"status": "stale", "decided_at": now}})
        raise HTTPException(status.HTTP_409_CONFLICT, "That task has changed since (finished or moved already).")
    if t.get("source") == "jira":
        db.handovers.update_one({"_id": hid}, {"$set": {"status": "approved", "decided_at": now,
                                                        "decided_note": f"Reassign {t.get('jira_key')} in Jira; it updates here on the next sync."}})
        return {"handover": _public_handover(db.handovers.find_one({"_id": hid})), "jira_url": t.get("jira_url")}
    to_id = body.to_id or h.get("to_id")
    if not to_id or to_id not in managed_ids(user) or to_id == h["from_id"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick someone in your team.")
    to = db.users.find_one({"_id": to_id, "active": True})
    if not to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That person isn't active.")
    est = (t.get("estimate_hours") or planning.task_hours(t)) + planning.HANDOVER_EXTRA_H
    db.tasks.update_one({"_id": t["_id"]}, {"$set": {
        "user_id": to_id, "estimate_hours": round(est, 2), "handed_over_from": h["from_id"], "handed_over_from_name": h["from_name"],
        "assigned_by": t.get("assigned_by") or user["_id"], "assigned_by_name": t.get("assigned_by_name") or user["name"], "updated_at": now},
        "$push": {"updates": {"at": now, "by": user["_id"], "by_name": user["name"], "status": t["status"],
                              "text": f"Handed over from {h['from_name']} (on leave {h['leave']['start']} to {h['leave']['end']})."}}})
    if t.get("google_event_id"):
        from .. import calsync
        calsync.remove_task_event(h["from_id"], t)
    db.handovers.update_one({"_id": hid}, {"$set": {"status": "approved", "decided_at": now, "to_id": to_id, "to_name": to["name"]}})
    notify.send(to_id, "task_assigned", f"{user['name']} handed you \u201c{t['title']}\u201d while {h['from_name']} is away", None, "/tasks")
    notify.send(h["from_id"], "handover", f"\u201c{t['title']}\u201d goes to {to['name']} while you're away", None, "/tasks")
    audit.record("task_handed_over", request, actor=user, target=to, detail=f"{t['title']} from {h['from_name']}")
    return {"handover": _public_handover(db.handovers.find_one({"_id": hid}))}


# ---------------------------------------------------------------- Eq. 1 view

@router.get("/commitments")
def commitments(user: dict = Depends(ready_user)) -> dict:
    """Your open work as the paper's unified commitment record, whatever tool each item came from."""
    rows = [planning.commitment(t) for t in get_db().tasks.find({"user_id": user["_id"], "status": {"$in": OPEN_STATES}})]
    by: dict[str, float] = {}
    for r in rows:
        by[r["source"]] = by.get(r["source"], 0) + r["effort_h"]
    return {"items": rows, "hours_by_source": {k: round(v, 2) for k, v in by.items()}}
