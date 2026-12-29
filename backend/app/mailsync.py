"""Checks connected Gmail inboxes for new mail and turns work emails into tasks."""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone

from . import ai, google, pipeline
from .config import get_settings
from .db import get_db

log = logging.getLogger("commitmentos.mail")
SKIP = "-category:promotions -category:social -category:forums -in:chats"
FIRST_SYNC_DAYS = 3
PER_SYNC = 30
MAX_AI_ATTEMPTS = 3
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(user_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(user_id, threading.Lock())


def sync_user(user_id: str) -> dict:
    """Fetch new inbox mail for one person and analyse it. Returns counts and any error."""
    lock = _lock(user_id)
    if not lock.acquire(blocking=False):
        return {"busy": True}
    try:
        return _sync(user_id)
    finally:
        lock.release()


def _sync(user_id: str) -> dict:
    db = get_db()
    s = get_settings()
    acct = db.gmail_accounts.find_one({"user_id": user_id})
    user = db.users.find_one({"_id": user_id})
    if not acct or not user:
        return {"error": "Gmail is not connected."}
    if google.GMAIL_SCOPE not in acct.get("scopes", [google.GMAIL_SCOPE]):
        from . import calsync
        return {"calendar": calsync.sync_calendar(user_id)}
    started = datetime.now(timezone.utc)
    out = {"new_emails": 0, "analysed": 0, "work_emails": 0, "tasks_created": 0, "error": None}
    try:
        token = google.access_token(google.decrypt(acct["refresh_token"]))
        last = acct.get("last_sync_at")
        if last:
            since = int((last - timedelta(hours=1)).timestamp())
            query = f"in:inbox after:{since} {SKIP}"
        else:
            query = f"in:inbox newer_than:{FIRST_SYNC_DAYS}d {SKIP}"
        known = set()
        for mid in google.list_message_ids(token, query, PER_SYNC):
            if db.emails.find_one({"user_id": user_id, "gmail_id": mid}, {"_id": 1}):
                known.add(mid)
                continue
            m = google.get_message(token, mid)
            if m["from_email"] == acct["email"].lower():
                continue  # mail the person sent themselves
            db.emails.insert_one({"_id": uuid.uuid4().hex, "user_id": user_id, **m, "status": "pending",
                                  "ai_attempts": 0, "fetched_at": datetime.now(timezone.utc)})
            out["new_emails"] += 1
        db.gmail_accounts.update_one({"_id": acct["_id"]}, {"$set": {"last_sync_at": started, "last_error": None}})
    except google.GoogleError as e:
        out["error"] = str(e)
        db.gmail_accounts.update_one({"_id": acct["_id"]}, {"$set": {"last_error": str(e), "last_error_at": started}})
        return out

    if google.CALENDAR_SCOPE in acct.get("scopes", []):
        from . import calsync
        out["calendar"] = calsync.sync_calendar(user_id, token)
    if s.ai_configured:
        r = analyse_pending(user)
        out.update({k: r[k] for k in ("analysed", "work_emails", "tasks_created")})
        if r["error"]:
            out["error"] = r["error"]
            db.gmail_accounts.update_one({"_id": acct["_id"]}, {"$set": {"last_error": r["error"], "last_error_at": started}})
    return out


def analyse_pending(user: dict) -> dict:
    db = get_db()
    out = {"analysed": 0, "work_emails": 0, "tasks_created": 0, "error": None}
    pending = db.emails.find({"user_id": user["_id"], "status": {"$in": ["pending", "failed"]},
                              "ai_attempts": {"$lt": MAX_AI_ATTEMPTS}}).sort("received_at", 1).limit(PER_SYNC)
    for e in list(pending):
        try:
            res = pipeline.analyse({**e, "source": e.get("source") or "gmail"}, user)
        except ai.AIError as err:
            db.emails.update_one({"_id": e["_id"]}, {"$set": {"status": "failed", "ai_error": str(err)}, "$inc": {"ai_attempts": 1}})
            out["error"] = str(err)
            if "API key" in str(err) or "no model" in str(err) or "usage limit" in str(err) or "free limit" in str(err) or "busy" in str(err):
                break  # the same problem would repeat for every email
            continue
        created = 0
        for t in res["tasks"]:
            if db.tasks.find_one({"user_id": user["_id"], "email_id": e["_id"], "title": t["title"]}, {"_id": 1}):
                continue
            task = new_task(user["_id"], t, source=e.get("source") or "gmail", email=e)
            db.tasks.insert_one(task)
            created += 1
            from . import calsync
            calsync.push_task_if_enabled(user["_id"], task)
        db.emails.update_one({"_id": e["_id"]}, {
            "$set": {"status": "analysed", "is_work": res["is_work"], "category": res["category"], "summary": res["summary"],
                     "task_count": len(res["tasks"]), "analysed_at": datetime.now(timezone.utc), "ai_error": None},
            "$unset": {"body": ""},  # the full text is no longer needed once analysed
            "$inc": {"ai_attempts": 1},
        })
        out["analysed"] += 1
        out["work_emails"] += int(res["is_work"])
        out["tasks_created"] += created
    return out


def new_task(user_id: str, t: dict, source: str, email: dict | None = None) -> dict:
    now = datetime.now(timezone.utc)
    doc = {
        "_id": uuid.uuid4().hex, "user_id": user_id, "title": t["title"], "details": t.get("details") or "",
        "kind": t.get("kind") or "task", "priority": t.get("priority") or "medium",
        "due_date": t.get("due_date"), "due_time": t.get("due_time"), "asked_by": t.get("asked_by"),
        "status": "open", "source": source, "created_at": now, "updated_at": now, "completed_at": None,
        "estimate_hours": t.get("estimate_hours"), "skill": (t.get("skill") or "").strip().lower() or None,
    }
    if email:
        doc.update(email_id=email["_id"], email_subject=email["subject"], email_from=email["from_name"],
                   thread_id=email.get("thread_id"))
    return doc


class SyncLoop:
    """Background thread that checks every connected inbox on a schedule."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        s = get_settings()
        if s.gmail_sync_minutes <= 0 or not s.gmail_configured:
            return
        self._thread = threading.Thread(target=self._run, args=(s.gmail_sync_minutes * 60,), daemon=True, name="gmail-sync")
        self._thread.start()
        log.info("Checking connected Gmail inboxes every %s minutes", s.gmail_sync_minutes)

    def stop(self) -> None:
        self._stop.set()

    def _run(self, every: int) -> None:
        while not self._stop.wait(30 if every > 30 else every):
            try:
                db = get_db()
                due = datetime.now(timezone.utc) - timedelta(seconds=every)
                for acct in db.gmail_accounts.find({"$or": [{"last_sync_at": None}, {"last_sync_at": {"$lt": due}}]}, {"user_id": 1}):
                    if self._stop.is_set():
                        return
                    u = db.users.find_one({"_id": acct["user_id"], "active": True}, {"_id": 1})
                    if u:
                        r = sync_user(acct["user_id"])
                        if r.get("new_emails") or r.get("error"):
                            log.info("Gmail check for %s: %s", acct["user_id"], r)
            except Exception:  # keep the loop alive; the next round tries again
                log.exception("Background Gmail check failed")
