"""Phase 17: people's own data.

- Anyone can download everything the app holds about them (one .zip of JSON files). Secrets are never in it:
  no password hash, no tokens, no two-step secret.
- HR can remove a former employee's personal data: connected accounts and tokens, their mail, chat messages,
  calendar copies, notifications, sessions and tasks the AI made from their inbox or chats are deleted; the
  account is kept only as an anonymous "Former employee" so timesheets, approvals and history still add up.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import audit, sessions
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles

router = APIRouter(prefix="/api", tags=["privacy"], dependencies=[Depends(csrf_guard)])
hr_only = require_roles("hr")
SECRET_FIELDS = {"password_hash", "refresh_token", "twofa", "twofa_pending", "token_version", "failed_logins", "locked_until"}
PERSONAL_SOURCES = ["gmail", "outlook", "slack", "teams"]


def _clean(doc: dict) -> dict:
    out = {}
    for k, v in doc.items():
        if k in SECRET_FIELDS:
            continue
        out[k] = v.isoformat() if isinstance(v, (datetime, date)) else _clean(v) if isinstance(v, dict) else v
    return out


@router.get("/me/export")
def export_my_data(request: Request, user: dict = Depends(ready_user)) -> StreamingResponse:
    db = get_db()
    uid = user["_id"]
    parts = {
        "profile": [_clean(user)],
        "tasks": [_clean(t) for t in db.tasks.find({"user_id": uid})],
        "tasks_you_assigned": [_clean(t) for t in db.tasks.find({"assigned_by": uid, "user_id": {"$ne": uid}}, {"title": 1, "user_id": 1, "status": 1, "due_date": 1})],
        "leave": [_clean(x) for x in db.leaves.find({"user_id": uid})],
        "time_entries": [_clean(x) for x in db.time_entries.find({"user_id": uid})],
        "timesheets": [_clean(x) for x in db.timesheets.find({"user_id": uid})],
        "meetings": [_clean(x) for x in db.meetings.find({"$or": [{"organizer_id": uid}, {"attendees.user_id": uid}]})],
        "notifications": [_clean(x) for x in db.notifications.find({"user_id": uid})],
        "emails_read_by_the_ai": [_clean(x) for x in db.emails.find({"user_id": uid}, {"body": 0})],
        "calendar_copy": [_clean(x) for x in db.calendar_events.find({"user_id": uid})],
        "connected_accounts": [_clean(x) for x in db.gmail_accounts.find({"user_id": uid})] + [_clean(x) for x in db.teams_accounts.find({"_id": uid})],
        "sessions": sessions.list_for(uid, None),
        "your_activity_log": [_clean(x) for x in db.audit_log.find({"$or": [{"actor_id": uid}, {"target_id": uid}]}).sort("at", -1).limit(2000)],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", "Everything CommitmentOS holds about you, as JSON. Passwords, tokens and two-step secrets are never included.\n"
                                 f"Made {datetime.now(timezone.utc).isoformat()} for {user['name']} ({user['employee_id']}).\n")
        for name, rows in parts.items():
            z.writestr(f"{name}.json", json.dumps(rows, indent=2, default=str))
    buf.seek(0)
    audit.record("data_exported", request, actor=user)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="CommitmentOS data {user["employee_id"]}.zip"'})


class EraseIn(BaseModel):
    confirm_employee_id: str = Field(max_length=40)


@router.post("/users/{user_id}/erase")
def erase_person(user_id: str, body: EraseIn, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if user.get("active", True):
        raise HTTPException(status.HTTP_409_CONFLICT, "Deactivate the account first. Only former employees' data can be removed.")
    if body.confirm_employee_id.strip().upper() != user["employee_id"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Type the employee ID ({user['employee_id']}) to confirm.")
    if user.get("erased_at"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already removed.")
    counts = {
        "emails": db.emails.delete_many({"user_id": user_id}).deleted_count,
        "chat_messages": db.chat_messages.delete_many({"user_id": user_id}).deleted_count,
        "calendar_copy": db.calendar_events.delete_many({"user_id": user_id}).deleted_count,
        "notifications": db.notifications.delete_many({"user_id": user_id}).deleted_count,
        "connected_accounts": db.gmail_accounts.delete_many({"user_id": user_id}).deleted_count + db.teams_accounts.delete_many({"_id": user_id}).deleted_count,
        "tasks_from_inbox_or_chats": db.tasks.delete_many({"user_id": user_id, "source": {"$in": PERSONAL_SOURCES}}).deleted_count,
        "load_history": db.load_snapshots.delete_many({"user_id": user_id}).deleted_count,
    }
    sessions.revoke_all(user_id)
    db.sessions.delete_many({"user_id": user_id})
    tag = user_id[:6].upper()
    db.users.update_one({"_id": user_id}, {"$set": {
        "name": f"Former employee {tag}", "email": f"erased-{user_id}@invalid.local", "phone": None, "slack_id": None, "skills": {},
        "chat_prefs": {}, "erased_at": datetime.now(timezone.utc), "erased_by": actor["_id"]},
        "$unset": {"twofa": "", "twofa_pending": "", "slack_checked_at": ""}, "$inc": {"token_version": 1}})
    audit.record("person_data_erased", request, actor=actor, target=user, detail=", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return {"removed": counts, "name_now": f"Former employee {tag}"}
