"""Append-only record of sign-ins and account changes, shown to HR."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Request

from .db import get_db
from .sessions import client_ip

LABELS = {
    "setup": "Created the first HR account",
    "login": "Signed in",
    "login_failed": "Failed sign-in",
    "account_locked": "Account locked after failed sign-ins",
    "logout": "Signed out",
    "password_changed": "Changed password",
    "user_created": "Added an employee",
    "user_updated": "Updated an employee",
    "password_reset": "Reset a password",
    "user_activated": "Reactivated an account",
    "user_deactivated": "Deactivated an account",
    "gmail_connected": "Connected Google",
    "gmail_disconnected": "Disconnected Google",
    "leave_requested": "Applied for leave",
    "leave_approved": "Approved leave",
    "leave_rejected": "Declined leave",
    "leave_cancelled": "Cancelled leave",
    "holiday_added": "Added a holiday",
    "holiday_removed": "Removed a holiday",
    "import_applied": "Imported from a file",
    "import_undone": "Undid an import",
    "task_assigned": "Assigned a task",
    "meeting_scheduled": "Scheduled a meeting",
    "meeting_cancelled": "Cancelled a meeting",
    "jira_synced": "Synced Jira",
    "jira_match": "Matched a Jira person",
    "automation_task": "Task added by an automation",
    "project_created": "Created a project",
    "skills_updated": "Set skills",
    "task_handed_over": "Handed over a task",
    "teams_connected": "Connected Microsoft Teams",
    "timesheet_submitted": "Submitted a timesheet",
    "login_throttled": "Too many wrong sign-ins from one network",
    "twofa_enabled": "Turned on two-step sign-in",
    "twofa_disabled": "Turned off two-step sign-in",
    "twofa_codes_renewed": "Made new recovery codes",
    "twofa_reset": "Reset two-step sign-in",
    "session_ended": "Ended a session",
    "signed_out_elsewhere": "Signed out other sessions",
    "signed_out_everywhere": "Signed someone out everywhere",
    "data_exported": "Downloaded their data",
    "person_data_erased": "Removed a former employee's personal data",
    "reply_drafted": "Drafted an email reply (not sent)",
    "timesheet_approved": "Approved a timesheet",
    "timesheet_rejected": "Sent a timesheet back",
    "timesheet_reopened": "Reopened a timesheet",
    "teams_disconnected": "Disconnected Microsoft Teams",
}


def record(action: str, request: Request | None, actor: dict | None = None, target: dict | None = None, detail: str | None = None) -> None:
    get_db().audit_log.insert_one({
        "at": datetime.now(timezone.utc),
        "action": action,
        "actor_id": actor["_id"] if actor else None,
        "actor_name": actor["name"] if actor else None,
        "target_id": target["_id"] if target else None,
        "target_name": target["name"] if target else None,
        "detail": detail,
        "ip": client_ip(request) if request and request.client else None,
    })


def recent(limit: int = 20) -> list[dict]:
    out = []
    for e in get_db().audit_log.find({}, {"_id": 0}).sort("at", -1).limit(limit):
        e["at"] = e["at"].isoformat()
        e["label"] = LABELS.get(e["action"], e["action"])
        out.append(e)
    return out
