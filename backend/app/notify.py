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
    db.notifications.insert_one({"_id": uuid.uuid4().hex, "user_id": user_id, "kind": kind, "title": title[:200],
                                 "body": (body or "")[:400] or None, "link": link, "key": key, "read": False,
                                 "created_at": datetime.now(timezone.utc)})
    return True
