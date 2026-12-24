"""Two-way link with each person's Google Calendar.

Reads: events from 14 days ago to 90 days ahead are copied so they show on the app's calendar
(only the owner sees titles; others never see them).
Writes: only when the person asks (or turns on auto-add), tasks and approved leave are added
as events. The app only ever changes or deletes events it created itself. A timed task that
clashes with an existing event is never added without the person saying so.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import google
from .config import get_settings
from .db import get_db

log = logging.getLogger("commitmentos.calendar")
PAST_DAYS, FUTURE_DAYS = 14, 90
TASK_MINUTES = {"meeting": 60, "review": 30}


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def _account(user_id: str) -> dict | None:
    acct = get_db().gmail_accounts.find_one({"user_id": user_id})
    if acct and google.CALENDAR_SCOPE in acct.get("scopes", []):
        return acct
    return None


def _token(acct: dict) -> str:
    return google.access_token(google.decrypt(acct["refresh_token"]))


def _parse(ev_time: dict, zone: ZoneInfo) -> tuple[str, str | None, datetime]:
    """(local date, local HH:MM or None for all-day, UTC datetime)."""
    if "dateTime" in ev_time:
        dt = datetime.fromisoformat(ev_time["dateTime"].replace("Z", "+00:00")).astimezone(zone)
        return dt.date().isoformat(), dt.strftime("%H:%M"), dt.astimezone(timezone.utc)
    d = date.fromisoformat(ev_time["date"])
    return d.isoformat(), None, datetime(d.year, d.month, d.day, tzinfo=zone).astimezone(timezone.utc)


def sync_calendar(user_id: str, token: str | None = None) -> dict:
    db = get_db()
    acct = _account(user_id)
    if not acct:
        return {"error": "Google Calendar is not connected."}
    zone = tz()
    now = datetime.now(timezone.utc)
    lo, hi = now - timedelta(days=PAST_DAYS), now + timedelta(days=FUTURE_DAYS)
    try:
        token = token or _token(acct)
        items = google.list_events(token, lo, hi)
    except google.GoogleError as e:
        db.gmail_accounts.update_one({"_id": acct["_id"]}, {"$set": {"cal_error": str(e)}})
        return {"error": str(e)}
    docs = []
    for ev in items:
        if ev.get("status") == "cancelled" or "start" not in ev:
            continue
        me = next((a for a in ev.get("attendees", []) if a.get("self")), None)
        if me and me.get("responseStatus") == "declined":
            continue
        sd, st, s_utc = _parse(ev["start"], zone)
        ed, et, e_utc = _parse(ev.get("end", ev["start"]), zone)
        if st is None:  # Google's all-day end date is the day after
            ed = (date.fromisoformat(ed) - timedelta(days=1)).isoformat() if ed > sd else sd
        own = (ev.get("extendedProperties", {}).get("private", {}) or {}).get("cos")
        docs.append({
            "_id": uuid.uuid4().hex, "user_id": user_id, "google_id": ev["id"], "title": (ev.get("summary") or "(no title)")[:200],
            "start_date": sd, "start_time": st, "end_date": ed, "end_time": et, "all_day": st is None,
            "start_utc": s_utc, "end_utc": e_utc, "location": (ev.get("location") or "")[:200] or None,
            "link": ev.get("htmlLink"), "meet": ev.get("hangoutLink"),
            "busy": ev.get("transparency") != "transparent", "created_by_app": own,
        })
    db.calendar_events.delete_many({"user_id": user_id, "source": {"$ne": "outlook"}})  # Outlook events have their own sync
    if docs:
        db.calendar_events.insert_many(docs)
    db.gmail_accounts.update_one({"_id": acct["_id"]}, {"$set": {"cal_synced_at": now, "cal_error": None}})
    return {"events": len(docs)}


def conflicts(user_id: str, day: str, start: str, minutes: int, ignore_google_id: str | None = None) -> list[dict]:
    zone = tz()
    s = datetime.fromisoformat(f"{day}T{start}").replace(tzinfo=zone).astimezone(timezone.utc)
    e = s + timedelta(minutes=minutes)
    out = []
    for ev in get_db().calendar_events.find({"user_id": user_id, "all_day": False, "busy": True,
                                             "start_utc": {"$lt": e}, "end_utc": {"$gt": s}}):
        if ev["google_id"] != ignore_google_id:
            out.append({"title": ev["title"], "start_time": ev["start_time"], "end_time": ev["end_time"]})
    return out


def _task_body(task: dict) -> dict:
    zone = get_settings().timezone
    desc = "\n".join(x for x in [task.get("details") or "",
                                 f"From the email: {task['email_subject']}" if task.get("email_subject") else "",
                                 "Added by CommitmentOS"] if x)
    body = {"summary": ("✓ " if task["status"] == "done" else "") + task["title"], "description": desc,
            "extendedProperties": {"private": {"cos": "task", "cos_id": task["_id"]}},
            "reminders": {"useDefault": True}}
    if task.get("due_time"):
        start = datetime.fromisoformat(f"{task['due_date']}T{task['due_time']}")
        end = start + timedelta(minutes=TASK_MINUTES.get(task.get("kind"), 30))
        body["start"] = {"dateTime": start.isoformat(), "timeZone": zone}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": zone}
        body["transparency"] = "opaque" if task.get("kind") == "meeting" else "transparent"
    else:
        d = date.fromisoformat(task["due_date"])
        body["start"] = {"date": d.isoformat()}
        body["end"] = {"date": (d + timedelta(days=1)).isoformat()}
        body["transparency"] = "transparent"
    return body


def push_task(user_id: str, task: dict, force: bool = False) -> dict:
    """Add or update a task's event. Returns {added|updated, conflicts} or {error}."""
    db = get_db()
    acct = _account(user_id)
    if not acct:
        return {"error": "Connect Google Calendar first (Email page → Connect Google)."}
    if not task.get("due_date"):
        return {"error": "Give the task a due date first."}
    clash = []
    if task.get("due_time"):
        clash = conflicts(user_id, task["due_date"], task["due_time"], TASK_MINUTES.get(task.get("kind"), 30), task.get("google_event_id"))
    if clash and not force:
        db.tasks.update_one({"_id": task["_id"]}, {"$set": {"calendar_conflicts": clash}})
        return {"conflicts": clash, "added": False}
    try:
        token = _token(acct)
        if task.get("google_event_id"):
            try:
                ev = google.patch_event(token, task["google_event_id"], _task_body(task))
                done = "updated"
            except google.GoogleError:  # deleted in Google: add it again
                ev = google.insert_event(token, _task_body(task))
                done = "added"
        else:
            ev = google.insert_event(token, _task_body(task))
            done = "added"
    except google.GoogleError as e:
        return {"error": str(e)}
    db.tasks.update_one({"_id": task["_id"]}, {"$set": {"google_event_id": ev["id"], "calendar_conflicts": clash, "calendar_link": ev.get("htmlLink")}})
    return {done: True, "conflicts": clash}


def remove_task_event(user_id: str, task: dict) -> dict:
    acct = _account(user_id)
    if task.get("google_event_id") and acct:
        try:
            google.delete_event(_token(acct), task["google_event_id"])
        except google.GoogleError as e:
            return {"error": str(e)}
    get_db().tasks.update_one({"_id": task["_id"]}, {"$unset": {"google_event_id": "", "calendar_link": "", "calendar_conflicts": ""}})
    return {"removed": True}


def push_task_if_enabled(user_id: str, task: dict) -> None:
    acct = _account(user_id)
    if acct and acct.get("push_tasks") and task.get("due_date"):
        r = push_task(user_id, task, force=False)
        if r.get("error"):
            log.info("Couldn't add task to Google Calendar: %s", r["error"])


LEAVE_LABEL = {"casual": "Casual leave", "sick": "Sick leave", "earned": "Earned leave", "wfh": "Working from home",
               "comp_off": "Comp off", "unpaid": "Unpaid leave", "other": "Leave"}


def push_leave(user_id: str, leave: dict) -> None:
    """Add approved leave to the person's own calendar, if they allow it."""
    acct = _account(user_id)
    if not acct or not acct.get("push_leave", True):
        return
    end = date.fromisoformat(leave["end_date"]) + timedelta(days=1)
    body = {"summary": LEAVE_LABEL.get(leave["type"], "Leave") + (" (half day)" if leave.get("half_day") else ""),
            "description": "Approved in CommitmentOS", "start": {"date": leave["start_date"]}, "end": {"date": end.isoformat()},
            "transparency": "transparent" if leave["type"] == "wfh" else "opaque",
            "extendedProperties": {"private": {"cos": "leave", "cos_id": leave["_id"]}}}
    try:
        ev = google.insert_event(_token(acct), body)
        get_db().leaves.update_one({"_id": leave["_id"]}, {"$set": {"google_event_id": ev["id"]}})
    except google.GoogleError as e:
        log.info("Couldn't add leave to Google Calendar: %s", e)


def remove_leave(user_id: str, leave: dict) -> None:
    acct = _account(user_id)
    if acct and leave.get("google_event_id"):
        try:
            google.delete_event(_token(acct), leave["google_event_id"])
        except google.GoogleError as e:
            log.info("Couldn't remove leave from Google Calendar: %s", e)
    get_db().leaves.update_one({"_id": leave["_id"]}, {"$unset": {"google_event_id": ""}})
