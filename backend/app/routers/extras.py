"""Phase 19: AI helpers and planning extras.

- Weekly summary: facts counted from the app's own data; the AI may only reword them.
- Draft reply: a reply to one of your own emails, kept in the app. Nothing is ever sent.
- Meeting notes to tasks: the AI suggests action items; nothing is saved until you pick them.
- GitHub pull request link on a task (only github.com pull request addresses).
- What-if: how a move of one task would change two people's load (Eq. 3), before anyone moves it.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from .. import ai, audit, planning
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from .planning import _num, _team, _today
from .tasks import OPEN_STATES, public_task

router = APIRouter(prefix="/api", tags=["extras"], dependencies=[Depends(csrf_guard)])
leaders = require_roles("team_lead", "manager", "hr")


def _ai_try(prompt: str, schema: dict) -> dict | None:
    """One AI call; None when the AI is off or fails, so every feature still works without it."""
    try:
        return ai.generate_json(prompt, schema, timeout=45)
    except Exception:  # noqa: BLE001 - provider down, no key, bad answer: fall back to the rule-based text
        return None


# ---------------------------------------------------------------- weekly summary

def week_facts(user: dict) -> dict:
    db = get_db()
    today = _today()
    since = today - timedelta(days=7)
    done = list(db.tasks.find({"user_id": user["_id"], "status": "done", "completed_at": {"$gte": datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc)}},
                              {"due_date": 1, "completed_at": 1}))
    on_time = sum(1 for t in done if not t.get("due_date") or (t.get("completed_at") and t["completed_at"].date().isoformat() <= t["due_date"]))
    open_tasks = list(db.tasks.find({"user_id": user["_id"], "status": {"$in": OPEN_STATES}}, {"due_date": 1, "title": 1, "priority": 1}))
    overdue = [t for t in open_tasks if t.get("due_date") and t["due_date"] < today.isoformat()]
    due_next = [t for t in open_tasks if t.get("due_date") and today.isoformat() <= t["due_date"] <= (today + timedelta(days=7)).isoformat()]
    monday = today - timedelta(days=today.weekday())
    logged = sum(sum((r.get("hours") or {}).values()) for ts in db.timesheets.find({"user_id": user["_id"], "week": monday.isoformat()}) for r in ts.get("rows", []))
    st = planning.team_state([user], today, today + timedelta(days=9))[user["_id"]]
    return {"done_7d": len(done), "on_time_7d": on_time, "open": len(open_tasks), "overdue": len(overdue),
            "due_next_7d": len(due_next), "logged_this_week_h": round(logged, 2), "load_next_10d": _num(st["load"]),
            "top_overdue": [t["title"] for t in sorted(overdue, key=lambda t: t["due_date"])[:3]]}


def rule_summary(name: str, f: dict) -> tuple[str, list[str]]:
    load = f["load_next_10d"]
    load_txt = "no planned work" if load in (None, 0) else f"{round(load * 100)}% of your time over the next 10 working days"
    text = (f"{name.split()[0]}, in the last 7 days you finished {f['done_7d']} task(s), {f['on_time_7d']} on time. "
            f"You have {f['open']} open, {f['overdue']} overdue and {f['due_next_7d']} due in the next week. "
            f"You've logged {f['logged_this_week_h']} h this week, and your open work fills {load_txt}.")
    tips = []
    if f["overdue"]:
        tips.append("Clear or re-date the overdue items first: " + "; ".join(f["top_overdue"]) + ".")
    if load and load > 1:
        tips.append("You have more work than time. Ask your lead to move something, or push a due date.")
    if not tips:
        tips.append("You're on track. Log your hours before Friday so your plan stays accurate.")
    return text, tips


@router.get("/ai/weekly-summary")
def weekly_summary(use_ai: bool = False, user: dict = Depends(ready_user)) -> dict:
    f = week_facts(user)
    text, tips = rule_summary(user["name"], f)
    source = "rules"
    if use_ai:
        ans = _ai_try(
            "Rewrite this weekly work summary in a warm, plain style in 3 short sentences, then give up to 2 practical tips. "
            "Use ONLY these numbers and titles; do not add any number, date or fact that is not here.\n"
            f"Summary: {text}\nFacts: {f}",
            {"type": "object", "properties": {"summary": {"type": "string"}, "tips": {"type": "array", "items": {"type": "string"}}},
             "required": ["summary", "tips"]})
        if ans and isinstance(ans.get("summary"), str) and ans["summary"].strip():
            text, tips, source = ans["summary"].strip()[:800], [str(x)[:200] for x in (ans.get("tips") or [])][:2] or tips, "ai"
    return {"summary": text, "tips": tips, "facts": f, "source": source}


# ---------------------------------------------------------------- draft reply (never sent)

class DraftIn(BaseModel):
    tone: Literal["professional", "friendly", "short"] = "professional"
    points: str = Field(default="", max_length=600)  # what the person wants to say


@router.post("/emails/{email_id}/draft-reply")
def draft_reply(email_id: str, body: DraftIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    e = db.emails.find_one({"_id": email_id, "user_id": user["_id"]}, {"body": 0})
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email not found.")
    first = (e.get("from_name") or "there").split()[0]
    me = user["name"]
    template = (f"Hi {first},\n\nThanks for your email about \"{e['subject']}\". "
                + (body.points.strip() + "\n\n" if body.points.strip() else "I've noted it and will come back to you with an update.\n\n")
                + f"Best regards,\n{me}")
    text, source = template, "template"
    ans = _ai_try(
        f"Write a {body.tone} email reply from {me} to {e.get('from_name') or 'the sender'}. "
        "Never promise a date, amount or decision that is not in the points below. No subject line.\n"
        f"Their subject: {e['subject']}\nWhat their email says (summary): {e.get('summary') or e.get('snippet') or ''}\n"
        f"Points {me} wants to make: {body.points or '(acknowledge and say an update will follow)'}",
        {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]})
    if ans and isinstance(ans.get("reply"), str) and ans["reply"].strip():
        text, source = ans["reply"].strip()[:3000], "ai"
    doc = {"_id": uuid.uuid4().hex, "user_id": user["_id"], "email_id": email_id, "text": text, "source": source,
           "created_at": datetime.now(timezone.utc)}
    db.email_drafts.insert_one(doc)
    audit.record("reply_drafted", request, actor=user, detail=e["subject"][:80])
    return {"id": doc["_id"], "text": text, "source": source, "subject": "Re: " + e["subject"],
            "note": "Saved here only. Copy it into your mail app to send it."}


# ---------------------------------------------------------------- meeting notes to tasks (suggest only)

class NotesIn(BaseModel):
    title: str = Field(default="Meeting", min_length=1, max_length=120)
    notes: str = Field(min_length=10, max_length=8000)


_ACTION = re.compile(r"\b(todo|to do|action|follow up|follow-up|send|review|prepare|fix|update|share|draft|schedule|check|call|email)\b", re.I)


def _valid_due(v, today: date) -> str | None:
    try:
        d = date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None
    return d.isoformat() if today <= d <= today + timedelta(days=365) else None


@router.post("/ai/meeting-notes")
def meeting_notes(body: NotesIn, user: dict = Depends(ready_user)) -> dict:
    today = _today()
    items: list[dict] = []
    source = "rules"
    ans = _ai_try(
        f"Today is {today.isoformat()} ({today.strftime('%A')}). From these meeting notes titled '{body.title}', list the concrete action items "
        f"that {user['name']} (or 'I'/'me') must do. Skip items owned by other people. Only give a due_date (YYYY-MM-DD) when the notes say one; "
        f"otherwise null.\nNOTES:\n{body.notes[:6000]}",
        {"type": "object", "properties": {"items": {"type": "array", "maxItems": 10, "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "priority": {"type": "string", "enum": ["low", "medium", "high"]},
            "due_date": {"type": ["string", "null"]}}, "required": ["title", "priority", "due_date"]}}}, "required": ["items"]})
    if ans and isinstance(ans.get("items"), list):
        for it in ans["items"][:10]:
            title = str((it or {}).get("title") or "").strip()[:120]
            if title:
                items.append({"title": title, "priority": it.get("priority") if it.get("priority") in ("low", "medium", "high") else "medium",
                              "due_date": _valid_due(it.get("due_date"), today)})
        source = "ai"
    if not items:
        for line in body.notes.splitlines():
            clean = line.strip(" -*\t•·").strip()
            if 6 <= len(clean) and _ACTION.search(clean):
                items.append({"title": clean[:120], "priority": "medium", "due_date": None})
            if len(items) >= 10:
                break
        source = "rules"
    return {"items": items, "source": source, "note": "Nothing is saved yet. Pick the ones to add to My tasks."}


# ---------------------------------------------------------------- GitHub pull request on a task

GITHUB_PR = re.compile(r"^https://github\.com/[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}/pull/\d{1,7}/?$")


class PrIn(BaseModel):
    url: str | None = Field(default=None, max_length=200)

    @field_validator("url")
    @classmethod
    def _u(cls, v):
        if v in (None, ""):
            return None
        v = v.strip()
        if not GITHUB_PR.match(v):
            raise ValueError("Paste a GitHub pull request link, like https://github.com/owner/repo/pull/12")
        return v.rstrip("/")


@router.put("/tasks/{task_id}/github-pr")
def set_pr(task_id: str, body: PrIn, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    t = db.tasks.find_one({"_id": task_id, "$or": [{"user_id": user["_id"]}, {"assigned_by": user["_id"]}]})
    if not t:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    pr = None
    if body.url:
        m = re.match(r"^https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", body.url)
        pr = {"url": body.url, "repo": f"{m.group(1)}/{m.group(2)}", "number": int(m.group(3))}
    db.tasks.update_one({"_id": task_id}, {"$set": {"github_pr": pr, "updated_at": datetime.now(timezone.utc)}})
    return public_task(db.tasks.find_one({"_id": task_id}))


# ---------------------------------------------------------------- what if this task moved?

class WhatIfIn(BaseModel):
    task_id: str
    to_user_id: str
    days: int = Field(default=10, ge=1, le=60)


@router.post("/planning/what-if")
def what_if(body: WhatIfIn, user: dict = Depends(leaders)) -> dict:
    db = get_db()
    team = {u["_id"]: u for u in _team(user)}
    # Only work you gave out: leads see their team's load as numbers, not everyone's task titles.
    t = db.tasks.find_one({"_id": body.task_id, "assigned_by": user["_id"], "status": {"$in": OPEN_STATES}})
    if not t or t["user_id"] not in team:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That isn't an open task you gave to someone in your team.")
    if body.to_user_id not in team or body.to_user_id == t["user_id"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pick someone else in your team.")
    start = _today()
    st = planning.team_state([team[t["user_id"]], team[body.to_user_id]], start, start + timedelta(days=body.days - 1))
    h = planning.remaining_hours(t)

    def side(uid: str, delta: float) -> dict:
        s = st[uid]
        before = planning.load(s["open_h"], s["meeting_h"], s["cap"])
        after = planning.load(max(0.0, s["open_h"] + delta), s["meeting_h"], s["cap"])
        return {"user_id": uid, "name": s["user"]["name"], "cap_h": s["cap"], "load_before": _num(before), "load_after": _num(after),
                "overloaded_after": after > 1}

    frm, to = side(t["user_id"], -h), side(body.to_user_id, +h)
    if to["overloaded_after"]:
        verdict = f"{to['name']} would have more work than time. Pick someone else or move the due date."
    elif (frm["load_after"] or 0) < (frm["load_before"] or 0):
        verdict = f"Moving it frees {round(h, 2):g} h for {frm['name']} and keeps {to['name']} within capacity."
    else:
        verdict = "No change in load."
    return {"task": {"id": t["_id"], "title": t["title"], "hours": round(h, 2), "due_date": t.get("due_date")},
            "from": frm, "to": to, "verdict": verdict, "note": "Nothing has moved. Use Delegate or a handover to move it."}


# ---------------------------------------------------------------- burnout warning

def burnout(user_ids: list[str], current: dict[str, float]) -> dict[str, dict]:
    """Flag people whose open work exceeded their time on most recent days (daily load snapshots), or is far over now."""
    since = (_today() - timedelta(days=14)).isoformat()
    days: dict[str, list[float]] = {u: [] for u in user_ids}
    for s in get_db().load_snapshots.find({"user_id": {"$in": user_ids}, "date": {"$gte": since}}, {"user_id": 1, "load": 1}):
        days[s["user_id"]].append(s["load"])
    out = {}
    for uid in user_ids:
        over = sum(1 for x in days[uid] if x > 1)
        now = current.get(uid)
        if len(days[uid]) >= 5 and over >= 0.7 * len(days[uid]):
            out[uid] = {"flag": True, "reason": f"Over capacity on {over} of the last {len(days[uid])} tracked days."}
        elif now is not None and now >= 1.25:
            out[uid] = {"flag": True, "reason": f"Open work is {round(now * 100)}% of their time."}
        else:
            out[uid] = {"flag": False, "reason": None}
    return out


# ---- sample data for a new install (HR only) ----

class SampleIn(BaseModel):
    remove: bool = False


@router.post("/admin/sample-data")
def sample_data(body: SampleIn, request: Request, user: dict = Depends(require_roles("hr"))) -> dict:
    """Adds invented sample people and work (or removes them) so a new install has something to show.
    The same code as backend/scripts/demo_data.py; the sample people use @example.com addresses."""
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent.parent / "scripts" / "demo_data.py"
    spec = importlib.util.spec_from_file_location("cos_demo_data", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lines: list[str] = []
    result = mod.main(["--remove"] if body.remove else [], log=lambda *a: lines.append(" ".join(str(x) for x in a)))
    audit.record("sample_data_removed" if body.remove else "sample_data_added", request, actor=user, detail=result)
    return {"result": result, "log": lines[-6:]}
