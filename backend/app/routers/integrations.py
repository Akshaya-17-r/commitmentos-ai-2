"""Integrations: status for HR, and the intake endpoint n8n (or any tool) uses to create tasks."""
from __future__ import annotations

import hmac
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from .. import slack, teams, ai, audit, events, notify
from ..config import get_settings
from ..db import get_db
from ..deps import ready_user, csrf_guard, require_roles
from ..mailsync import new_task
from ..models import iso
from .tasks import _TIME, Kind, Priority, public_task

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
hr_only = require_roles("hr")


@router.get("/status", dependencies=[Depends(csrf_guard)])
def integrations_status(user: dict = Depends(hr_only)) -> dict:
    s = get_settings()
    db = get_db()
    jira_st = db.settings.find_one({"_id": "jira"}) or {}
    log = [{"event": d["event"], "at": iso(d["at"]), "status": d.get("status"), "error": d.get("error")}
           for d in db.webhook_log.find({}).sort("at", -1).limit(15)]
    return {
        "ai": ai.status(),
        "google": {"configured": s.gmail_configured, "connected_people": db.gmail_accounts.count_documents({})},
        "jira": {"configured": s.jira_configured, "last_sync_at": iso(jira_st.get("last_sync_at")), "last_error": jira_st.get("last_error")},
        "n8n": {"webhook": bool(s.n8n_webhook_url), "signed": bool(s.n8n_secret), "intake": bool(s.n8n_intake_key), "deliveries": log},
        "slack": {"configured": s.slack_configured, "socket": s.slack_socket, "connected": slack.status["connected"],
                  "digest_channel": s.slack_digest_channel or None, "read_channels": sorted(slack.read_channels()),
                  "last_error": slack.status["last_error"], "matched_people": db.users.count_documents({"slack_id": {"$nin": [None, ""]}, "active": True})},
        "more": {"zoom": bool(s.zoom_account_id and s.zoom_client_id and s.zoom_client_secret), "notion": bool(s.notion_token and s.notion_parent_page_id),
                 "drive": s.google_drive_enabled and s.gmail_configured, "outlook": s.teams_graph_configured and any(f in s.ms_features for f in ("mail", "calendar")),
                 "ms_features": s.ms_features},
        "teams": {"webhook": bool(s.teams_workflow_url), "graph": s.teams_graph_configured, "connected_people": db.teams_accounts.count_documents({}),
                  "last_error": teams.status["last_error"], "last_post_at": teams.status["last_post_at"]},
    }


@router.get("/available")
def available(user: dict = Depends(ready_user)) -> dict:
    """Which optional extras are switched on, so the app only offers what works. No details or keys."""
    from .. import google, notion, zoom
    s = get_settings()
    acct = get_db().gmail_accounts.find_one({"user_id": user["_id"]}, {"scopes": 1}) or {}
    return {"zoom": zoom.configured(), "notion": notion.configured(), "drive_enabled": s.google_drive_enabled and s.gmail_configured,
            "drive_allowed": google.DRIVE_SCOPE in (acct.get("scopes") or [])}


@router.post("/check", dependencies=[Depends(csrf_guard)])
def check_all(user: dict = Depends(hr_only)) -> dict:
    """One small real call to every service; also saved to backend/connection-report.json (no secrets)."""
    from .. import doctor
    return doctor.run()


@router.post("/n8n/test", dependencies=[Depends(csrf_guard)])
def n8n_test(user: dict = Depends(hr_only)) -> dict:
    if not get_settings().n8n_webhook_url:
        raise HTTPException(status.HTTP_409_CONFLICT, "Set N8N_WEBHOOK_URL in backend/.env first.")
    events.emit("test.ping", {"by": user["name"], "message": "Hello from CommitmentOS"})
    return {"ok": True}


class IntakeIn(BaseModel):
    employee: str = Field(min_length=2, max_length=120, description="Employee ID or work email")
    title: str = Field(min_length=2, max_length=120)
    details: str = Field(default="", max_length=500)
    kind: Kind = "task"
    priority: Priority = "medium"
    due_date: date | None = None
    due_time: str | None = None
    source_label: str = Field(default="n8n", max_length=40)

    @field_validator("due_time")
    @classmethod
    def _t(cls, v):
        if v in (None, ""):
            return None
        if not _TIME.match(v):
            raise ValueError("Use a time like 14:30.")
        return v


@router.post("/tasks", status_code=201)
def intake(body: IntakeIn, request: Request, x_commitmentos_key: str = Header(default="")) -> dict:
    """For n8n and other tools. Authenticated with the N8N_INTAKE_KEY header, not a sign-in cookie."""
    key = get_settings().n8n_intake_key
    if not key or not hmac.compare_digest(x_commitmentos_key, key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong X-CommitmentOS-Key.")
    db = get_db()
    who = body.employee.strip()
    u = db.users.find_one({"active": True, "$or": [{"employee_id": who.upper()}, {"email": who.lower()}]})
    if not u:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No active employee '{who}'.")
    data = body.model_dump()
    data["due_date"] = body.due_date.isoformat() if body.due_date else None
    if not data["due_date"]:
        data["due_time"] = None
    doc = new_task(u["_id"], data, source="automation")
    doc["automation"] = body.source_label
    db.tasks.insert_one(doc)
    notify.send(u["_id"], "automation", f"New task from {body.source_label}: \u201c{doc['title']}\u201d", body.details or None, "/tasks")
    audit.record("automation_task", request, target=u, detail=f"{body.source_label}: {doc['title']}")
    return {"task": public_task(doc), "employee": {"name": u["name"], "employee_id": u["employee_id"]}, "created_at": datetime.now(timezone.utc).isoformat()}
