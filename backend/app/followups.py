"""Automatic follow-ups: reminders before a due date, chasers for overdue or quiet tasks,
and a nudge to approvers about leave waiting too long. In-app notifications only.

Each reminder has a key, so running this often never sends the same one twice.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from . import notify
from .config import get_settings
from .db import get_db

log = logging.getLogger("commitmentos.followups")
OPEN = ["open", "in_progress", "blocked"]
QUIET_DAYS = 3
MAX_OVERDUE_DAYS = 3  # stop chasing after this many daily reminders


def run_once() -> dict:
    from .routers.tasks import today
    db = get_db()
    d0 = today()
    d, tomorrow = d0.isoformat(), (d0 + timedelta(days=1)).isoformat()
    now = datetime.now(timezone.utc)
    sent = {"due_soon": 0, "due_today": 0, "overdue": 0, "quiet": 0, "leave_waiting": 0}
    active = {u["_id"] for u in db.users.find({"active": True}, {"_id": 1})}

    for t in db.tasks.find({"status": {"$in": OPEN}, "user_id": {"$in": list(active)}}):
        who, title, due = t["user_id"], t["title"], t.get("due_date")
        by = t.get("assigned_by")
        if due == tomorrow:
            sent["due_soon"] += notify.send(who, "reminder", f"Due tomorrow: \u201c{title}\u201d", None, "/tasks", key=f"soon:{t['_id']}:{due}")
        elif due == d:
            sent["due_today"] += notify.send(who, "reminder", f"Due today: \u201c{title}\u201d",
                                             f"At {t['due_time']}" if t.get("due_time") else None, "/tasks", key=f"today:{t['_id']}:{due}")
        elif due and due < d and by:
            late = (d0 - datetime.fromisoformat(due).date()).days
            if late <= MAX_OVERDUE_DAYS:
                sent["overdue"] += notify.send(who, "overdue", f"Overdue by {late} day{'s' if late > 1 else ''}: \u201c{title}\u201d",
                                               "Finish it, or add an update so it's clear where it stands.", "/tasks", key=f"late:{t['_id']}:{d}")
                notify.send(by, "overdue", f"\u201c{title}\u201d is {late} day{'s' if late > 1 else ''} overdue",
                            None, "/delegate", key=f"late-by:{t['_id']}:{d}")
        if by and t.get("last_update_at") and now - t["last_update_at"] >= timedelta(days=QUIET_DAYS) and t["status"] != "blocked":
            stamp = t["last_update_at"].date().isoformat()
            sent["quiet"] += notify.send(who, "quiet", f"No update on \u201c{title}\u201d for {QUIET_DAYS}+ days",
                                         "A one-line update helps whoever assigned it.", "/tasks", key=f"quiet:{t['_id']}:{stamp}")

    sent["milestones"] = 0
    for m in db.milestones.find({"done": {"$ne": True}, "due_date": {"$lte": tomorrow}}):
        p = db.projects.find_one({"_id": m["project_id"], "status": {"$nin": ["archived", "done"]}}, {"owner_id": 1, "name": 1})
        if not p:
            continue
        if m["due_date"] == tomorrow:
            sent["milestones"] += notify.send(p["owner_id"], "milestone", f"Milestone due tomorrow: {m['name']} ({p['name']})", None, f"/projects/{m['project_id']}", key=f"ms-soon:{m['_id']}:{m['due_date']}")
        elif m["due_date"] < d:
            sent["milestones"] += notify.send(p["owner_id"], "milestone", f"Milestone missed: {m['name']} ({p['name']})", "Mark it done, or move its date.", f"/projects/{m['project_id']}", key=f"ms-late:{m['_id']}:{m['due_date']}")

    for lv in db.leaves.find({"status": "pending", "created_at": {"$lt": now - timedelta(days=2)}}):
        owner = db.users.find_one({"_id": lv["user_id"]}, {"name": 1})
        if owner:
            sent["leave_waiting"] += notify.send(lv.get("approver_id"), "leave_waiting", f"{owner['name']}'s leave request is waiting for you",
                                                 f"{lv['start_date']} to {lv['end_date']}", "/leave", key=f"leave-wait:{lv['_id']}")
    try:  # once a day: store everyone's load for the Reports trend (Phase 15)
        from .routers.reports import snapshot_loads
        snapshot_loads()
    except Exception:  # noqa: BLE001 - a report snapshot must never stop reminders
        pass
    return sent


class FollowUpLoop:
    def __init__(self) -> None:
        self._stop = threading.Event()

    def start(self) -> None:
        minutes = get_settings().followup_minutes
        if minutes > 0:
            threading.Thread(target=self._run, args=(minutes * 60,), daemon=True, name="followups").start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, every: int) -> None:
        while not self._stop.wait(every):
            try:
                r = run_once()
                if any(r.values()):
                    log.info("Follow-ups sent: %s", r)
            except Exception:
                log.exception("Follow-up round failed")
