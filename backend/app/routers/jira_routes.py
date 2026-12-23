"""Jira status, people matching (HR) and sprint workload (leads)."""
from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from .. import audit, jira
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from ..models import iso
from .leave import managed_ids

router = APIRouter(prefix="/api/jira", tags=["jira"], dependencies=[Depends(csrf_guard)])
hr_only = require_roles("hr")
leaders = require_roles("team_lead", "manager", "hr")


@router.get("/status")
def jira_status(user: dict = Depends(ready_user)) -> dict:
    s = get_settings()
    st = get_db().settings.find_one({"_id": "jira"}) or {}
    out = {"configured": s.jira_configured, "site": s.jira_base_url.rstrip("/") or None, "last_sync_at": iso(st.get("last_sync_at")),
           "my_issues": get_db().tasks.count_documents({"user_id": user["_id"], "source": "jira", "status": {"$ne": "done"}})}
    if user["role"] == "hr":
        out.update(last_error=st.get("last_error"), last_result=st.get("last_result"), jql=s.jira_jql, sync_minutes=s.jira_sync_minutes,
                   missing=[k for k, v in (("JIRA_BASE_URL", s.jira_base_url), ("JIRA_EMAIL", s.jira_email), ("JIRA_API_TOKEN", s.jira_api_token)) if not v])
    return out


@router.post("/sync")
def sync_now(request: Request, user: dict = Depends(hr_only)) -> dict:
    r = jira.sync()
    if r.get("error"):
        raise HTTPException(status.HTTP_409_CONFLICT, r["error"])
    if r.get("busy"):
        return {"busy": True}
    audit.record("jira_synced", request, actor=user, detail=f"{r['issues']} issues")
    return r


@router.get("/people")
def people(user: dict = Depends(hr_only)) -> dict:
    db = get_db()
    names = {u["_id"]: u["name"] for u in db.users.find({}, {"name": 1})}
    counts = defaultdict(int)
    for i in db.jira_issues.find({"category": {"$ne": "done"}}, {"assignee_id": 1}):
        counts[i.get("assignee_id")] += 1
    rows = sorted(db.jira_people.find({}), key=lambda p: (p.get("user_id") is not None, p.get("display_name") or ""))
    return {"items": [{"account_id": p["account_id"], "display_name": p.get("display_name"), "email": p.get("email"),
                       "user_id": p.get("user_id"), "user_name": names.get(p.get("user_id") or ""), "manual": p.get("manual", False),
                       "open_issues": counts.get(p["account_id"], 0)} for p in rows]}


class MatchIn(BaseModel):
    user_id: str | None = None  # None = this Jira person is not one of our employees


@router.post("/people/{account_id}")
def set_match(account_id: str, body: MatchIn, request: Request, user: dict = Depends(hr_only)) -> dict:
    db = get_db()
    if not db.jira_people.find_one({"account_id": account_id}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jira person not found.")
    if body.user_id and not db.users.find_one({"_id": body.user_id, "active": True}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    db.jira_people.update_one({"account_id": account_id}, {"$set": {"user_id": body.user_id, "manual": True}})
    audit.record("jira_match", request, actor=user, detail=account_id)
    r = jira.sync() if get_settings().jira_configured else {}
    return {"ok": True, "sync": r}


def sprint_workload(user: dict) -> list[dict]:
    """Active sprints with per-person counts for the people this person leads (HR: everyone)."""
    db = get_db()
    if user["role"] == "hr":
        ids = None
    else:
        ids = list(managed_ids(user)) + [user["_id"]]
    filt: dict = {"sprint.state": "active", "user_id": {"$ne": None}}
    if ids is not None:
        filt["user_id"] = {"$in": ids}
    names = {u["_id"]: u["name"] for u in db.users.find({}, {"name": 1})}
    sprints: dict = {}
    for i in db.jira_issues.find(filt):
        sp = sprints.setdefault(i["sprint"]["name"], {"name": i["sprint"]["name"], "end": i["sprint"].get("end"), "people": {}})
        p = sp["people"].setdefault(i["user_id"], {"name": names.get(i["user_id"], "—"), "todo": 0, "in_progress": 0, "done": 0, "points": 0.0, "points_done": 0.0, "overdue": 0})
        p[{"open": "todo", "in_progress": "in_progress", "done": "done"}[i["category"]]] += 1
        p["points"] += i.get("points") or 0
        if i["category"] == "done":
            p["points_done"] += i.get("points") or 0
        elif i.get("due_date") and i["due_date"] < __import__("datetime").date.today().isoformat():
            p["overdue"] += 1
    out = []
    for sp in sprints.values():
        people = sorted(sp["people"].values(), key=lambda x: -(x["todo"] + x["in_progress"]))
        total = {k: sum(p[k] for p in people) for k in ("todo", "in_progress", "done", "points", "points_done", "overdue")}
        out.append({"name": sp["name"], "end": sp["end"], "people": people, "total": total})
    return sorted(out, key=lambda s: s["end"] or "")


@router.get("/sprints")
def sprints(user: dict = Depends(leaders)) -> dict:
    return {"items": sprint_workload(user), "site": get_settings().jira_base_url.rstrip("/") or None}
