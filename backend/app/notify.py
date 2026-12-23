"""Notifications: the bell in the app, an n8n event, and (Phase 12) a Slack or Teams message to the person
when those are set up and the person hasn't turned them off."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .db import get_db


def send(user_id: str | None, kind: str, title: str, body: str | None = None, link: str | None = None, key: str | None = None,
         buttons: list[dict] | None = None, channels: bool = True) -> bool:
    """Add a notification. With `key`, the same notification is never added twice. `buttons` ({"id", "text", "style"})
    become Slack buttons; `channels=False` keeps it in the app (e.g. a task that came from that same chat)."""
    if not user_id:
        return False
    db = get_db()
    if key and db.notifications.find_one({"user_id": user_id, "key": key}, {"_id": 1}):
        return False
    _emit(user_id, kind, title, body, link)
    if channels:
        _to_chat(user_id, title, body, link, buttons)
    db.notifications.insert_one({"_id": uuid.uuid4().hex, "user_id": user_id, "kind": kind, "title": title[:200],
                                 "body": (body or "")[:400] or None, "link": link, "key": key, "read": False,
                                 "created_at": datetime.now(timezone.utc)})
    return True


def _emit(user_id: str, kind: str, title: str, body: str | None, link: str | None) -> None:
    """Every notification is also an event for n8n (and, later, Slack and Teams)."""
    from . import events
    u = get_db().users.find_one({"_id": user_id}, {"name": 1, "email": 1, "employee_id": 1, "role": 1})
    if u:
        events.emit(f"notification.{kind}", {"to": {"name": u["name"], "email": u["email"], "employee_id": u["employee_id"], "role": u["role"]},
                                             "title": title, "body": body, "link": link})


def _to_chat(user_id: str, title: str, body: str | None, link: str | None, buttons: list[dict] | None) -> None:
    from . import slack, teams
    from .config import get_settings
    s = get_settings()
    if not (s.slack_configured or s.teams_workflow_url):
        return
    u = get_db().users.find_one({"_id": user_id})
    if not u or not u.get("active", True):
        return
    if s.slack_configured:
        slack.send_dm_later(u, title, body, link, buttons)
    if s.teams_workflow_url:
        teams.send_dm_later(u, title, body, link)
