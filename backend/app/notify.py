"""In-app notifications (the bell). Nothing is emailed or sent outside the app."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .db import get_db


def send(user_id: str | None, kind: str, title: str, body: str | None = None, link: str | None = None, key: str | None = None) -> bool:
    """Add a notification. With `key`, the same notification is never added twice."""
    if not user_id:
        return False
    db = get_db()
    if key and db.notifications.find_one({"user_id": user_id, "key": key}, {"_id": 1}):
        return False
    _emit(user_id, kind, title, body, link)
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
