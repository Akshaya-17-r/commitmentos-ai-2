"""Meeting scheduler.

Finds times when people are free, using only free/busy: each person's Google Calendar busy blocks,
approved leave and holidays. Nobody ever sees another person's event titles.
Nothing is booked until the organizer picks a time and presses "Send invites"; right before that,
everyone's calendar is read again, and a clash with a required person needs the organizer's OK.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator

from .. import audit, calsync, google, notify
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, ready_user
from ..models import iso

router = APIRouter(prefix="/api/meetings", tags=["meetings"], dependencies=[Depends(csrf_guard)])
STEP = 15  # minutes between candidate start times


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def reachable(user: dict) -> set[str]:
    from .users import scope_filter
    return {u["_id"] for u in get_db().users.find({**scope_filter(user), "active": True}, {"_id": 1})}


class SuggestIn(BaseModel):
    required: list[str] = Field(min_length=1, max_length=25)
    optional: list[str] = Field(default_factory=list, max_length=25)
    duration: int = Field(default=30, ge=15, le=240)
    start: date
    end: date

    @model_validator(mode="after")
    def _c(self):
        if self.end < self.start or (self.end - self.start).days > 13:
            raise ValueError("Search at most 14 days at a time.")
        return self


def _people(user: dict, ids: list[str]) -> list[dict]:
    allowed = reachable(user) | {user["_id"]}
    bad = [i for i in ids if i not in allowed]
    if bad:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "You can only invite people you work with.")
    return list(get_db().users.find({"_id": {"$in": ids}, "active": True}))


def _availability(user_ids: list[str], start: date, end: date, refresh: bool) -> dict:
    """Busy blocks (UTC) per person, plus who has a calendar we can read. Titles are never kept here."""
    db = get_db()
    connected = set()
    for a in db.gmail_accounts.find({"user_id": {"$in": user_ids}}):
        if google.CALENDAR_SCOPE in a.get("scopes", []):
            connected.add(a["user_id"])
            if refresh:
                calsync.sync_calendar(a["user_id"])
    zone = _tz()
    lo = datetime.combine(start, time(0), zone).astimezone(timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time(0), zone).astimezone(timezone.utc)
    busy: dict[str, list[tuple[datetime, datetime]]] = {u: [] for u in user_ids}
    for ev in db.calendar_events.find({"user_id": {"$in": user_ids}, "busy": True, "start_utc": {"$lt": hi}, "end_utc": {"$gt": lo}},
                                      {"user_id": 1, "start_utc": 1, "end_utc": 1, "all_day": 1}):
        busy[ev["user_id"]].append((ev["start_utc"], ev["end_utc"]))
    for m in db.meetings.find({"status": "scheduled", "start_utc": {"$lt": hi}, "end_utc": {"$gt": lo},
                               "attendees.user_id": {"$in": user_ids}}, {"attendees": 1, "start_utc": 1, "end_utc": 1, "google_event_id": 1}):
        for a in m["attendees"]:  # meetings booked here, for people whose Google copy we can't see
            if a["user_id"] in busy and a.get("response") != "no" and a["user_id"] not in connected:
                busy[a["user_id"]].append((m["start_utc"], m["end_utc"]))
    leave: dict[str, set[str]] = {u: set() for u in user_ids}
    for lv in db.leaves.find({"user_id": {"$in": user_ids}, "status": "approved", "start_date": {"$lte": end.isoformat()},
                              "end_date": {"$gte": start.isoformat()}}):
        d = max(date.fromisoformat(lv["start_date"]), start)
        while d <= min(date.fromisoformat(lv["end_date"]), end):
            leave[lv["user_id"]].add(d.isoformat())
            d += timedelta(days=1)
    holidays = {h["date"]: h["name"] for h in db.holidays.find({"date": {"$gte": start.isoformat(), "$lte": end.isoformat()}, "optional": {"$ne": True}})}
    return {"busy": busy, "connected": connected, "leave": leave, "holidays": holidays}


def _state(uid: str, s: datetime, e: datetime, day: str, av: dict) -> str:
    if day in av["leave"][uid]:
        return "leave"
    if any(a < e and b > s for a, b in av["busy"][uid]):
        return "busy"
    return "free" if uid in av["connected"] else "unknown"


@router.post("/suggest")
def suggest(body: SuggestIn, user: dict = Depends(ready_user)) -> dict:
    req_ids = list(dict.fromkeys([user["_id"], *body.required]))
    opt_ids = [i for i in dict.fromkeys(body.optional) if i not in req_ids]
    people = {u["_id"]: u for u in _people(user, req_ids + opt_ids)}
    av = _availability(list(people), body.start, body.end, refresh=True)
    s = get_settings()
    zone = _tz()
    now = datetime.now(timezone.utc)
    w0, w1 = _hm(s.work_start), _hm(s.work_end)
    slots = []
    d = body.start
    while d <= body.end:
        iso_d = d.isoformat()
        if d.weekday() < 5 and iso_d not in av["holidays"]:
            t = datetime.combine(d, w0, zone)
            last = datetime.combine(d, w1, zone) - timedelta(minutes=body.duration)
            while t <= last:
                su, eu = t.astimezone(timezone.utc), (t + timedelta(minutes=body.duration)).astimezone(timezone.utc)
                if su > now + timedelta(minutes=10):
                    states = {uid: _state(uid, su, eu, iso_d, av) for uid in people}
                    req_bad = sum(1 for u in req_ids if states[u] in ("busy", "leave"))
                    opt_bad = sum(1 for u in opt_ids if states[u] in ("busy", "leave"))
                    unknown = sum(1 for u in people if states[u] == "unknown")
                    slots.append({"date": iso_d, "start": t.strftime("%H:%M"), "end": (t + timedelta(minutes=body.duration)).strftime("%H:%M"),
                                  "required_busy": req_bad, "optional_busy": opt_bad, "unknown": unknown,
                                  "people": [{"id": u, "state": states[u]} for u in people],
                                  "_score": (req_bad, opt_bad, unknown, (t.hour < 10 or t.hour >= 17), iso_d, t.strftime("%H:%M"))})
                t += timedelta(minutes=STEP)
        d += timedelta(days=1)
    slots.sort(key=lambda x: x["_score"])
    # keep variety: at most 3 per day among the top suggestions
    picked, per_day = [], {}
    for sl in slots:
        if per_day.get(sl["date"], 0) < 3:
            picked.append(sl)
            per_day[sl["date"]] = per_day.get(sl["date"], 0) + 1
        if len(picked) == 9:
            break
    for sl in picked:
        sl.pop("_score")
    picked.sort(key=lambda x: (x["required_busy"], x["date"], x["start"]))
    return {
        "slots": picked,
        "people": [{"id": u, "name": p["name"], "required": u in req_ids, "calendar": u in av["connected"]} for u, p in people.items()],
        "holidays": [{"date": k, "name": v} for k, v in sorted(av["holidays"].items())],
        "all_free": bool(picked) and picked[0]["required_busy"] == 0,
    }


class CreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    agenda: str = Field(default="", max_length=1000)
    required: list[str] = Field(min_length=1, max_length=25)
    optional: list[str] = Field(default_factory=list, max_length=25)
    date: date
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    duration: int = Field(ge=15, le=240)
    add_meet: bool = True
    video: Literal["meet", "zoom", "none"] | None = None  # Phase 16; None keeps the old add_meet choice
    location: str = Field(default="", max_length=200)
    force: bool = False


def _public(m: dict, names: dict[str, str], viewer: dict) -> dict:
    me = next((a for a in m["attendees"] if a["user_id"] == viewer["_id"]), None)
    return {"id": m["_id"], "title": m["title"], "agenda": m.get("agenda"), "date": m["date"], "start": m["start"], "end": m["end"],
            "duration": m["duration"], "organizer_id": m["organizer_id"], "organizer_name": names.get(m["organizer_id"], "—"),
            "mine": m["organizer_id"] == viewer["_id"], "status": m["status"], "meet": m.get("meet"), "link": m.get("link"),
            "location": m.get("location"), "google_invites": bool(m.get("google_event_id")), "video": m.get("video") or ("meet" if m.get("meet") else None),
            "my_response": me.get("response") if me else None,
            "attendees": [{"id": a["user_id"], "name": names.get(a["user_id"], "—"), "required": a["required"], "response": a.get("response")}
                          for a in m["attendees"]], "created_at": iso(m.get("created_at"))}


@router.post("", status_code=201)
def create(body: CreateIn, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    req_ids = list(dict.fromkeys([user["_id"], *body.required]))
    opt_ids = [i for i in dict.fromkeys(body.optional) if i not in req_ids]
    people = {u["_id"]: u for u in _people(user, req_ids + opt_ids)}
    zone = _tz()
    start_local = datetime.combine(body.date, _hm(body.start), zone)
    if start_local.astimezone(timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That time has already passed.")
    end_local = start_local + timedelta(minutes=body.duration)
    su, eu = start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)
    # Read everyone's calendar again right now: things may have changed since the suggestions.
    av = _availability(list(people), body.date, body.date, refresh=True)
    clashes = [{"name": people[u]["name"], "state": st, "required": u in req_ids}
               for u in people if (st := _state(u, su, eu, body.date.isoformat(), av)) in ("busy", "leave")]
    if body.date.isoformat() in av["holidays"] and not body.force:
        return {"needs_confirm": True, "clashes": clashes, "message": f"{body.date.isoformat()} is a holiday ({av['holidays'][body.date.isoformat()]})."}
    if any(c["required"] for c in clashes) and not body.force:
        return {"needs_confirm": True, "clashes": clashes, "message": "Someone who must attend is no longer free at this time."}

    now = datetime.now(timezone.utc)
    m = {"_id": uuid.uuid4().hex, "organizer_id": user["_id"], "title": body.title.strip(), "agenda": body.agenda.strip() or None,
         "date": body.date.isoformat(), "start": body.start, "end": end_local.strftime("%H:%M"), "duration": body.duration,
         "start_utc": su, "end_utc": eu, "location": body.location.strip() or None, "status": "scheduled",
         "attendees": [{"user_id": u, "required": u in req_ids, "response": "yes" if u == user["_id"] else None} for u in people],
         "created_at": now}
    video = body.video or ("meet" if body.add_meet else "none")
    notes: list[str] = []
    if video == "zoom":
        from .. import zoom
        if not zoom.configured():
            raise HTTPException(status.HTTP_409_CONFLICT, "Zoom isn't set up. Ask HR to add the Zoom app to backend/.env, or pick Google Meet.")
        try:
            z = zoom.create_meeting(m["title"], start_local, body.duration, m["agenda"] or "")
            m.update(video="zoom", meet=z["join_url"], zoom_id=z["id"])
        except (zoom.ZoomError, httpx.HTTPError) as e:
            notes.append(f"No Zoom link: {e}")
    acct = db.gmail_accounts.find_one({"user_id": user["_id"]})
    google_note = None
    if acct and google.CALENDAR_SCOPE in acct.get("scopes", []):
        emails = {a["user_id"]: a["email"] for a in db.gmail_accounts.find({"user_id": {"$in": list(people)}}, {"user_id": 1, "email": 1})}
        ev_body = {
            "summary": m["title"], "description": (m["agenda"] or "") + (f"\n\nJoin Zoom: {m['meet']}" if m.get("video") == "zoom" else "") + "\n\nScheduled with CommitmentOS",
            "start": {"dateTime": start_local.replace(tzinfo=None).isoformat(), "timeZone": get_settings().timezone},
            "end": {"dateTime": end_local.replace(tzinfo=None).isoformat(), "timeZone": get_settings().timezone},
            "attendees": [{"email": emails.get(u) or people[u]["email"], "optional": u not in req_ids} for u in people if u != user["_id"]],
            "extendedProperties": {"private": {"cos": "meeting", "cos_id": m["_id"]}},
        }
        if m["location"] or m.get("video") == "zoom":
            ev_body["location"] = m["location"] or m["meet"]
        if video == "meet":
            ev_body["conferenceData"] = {"createRequest": {"requestId": m["_id"], "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
        try:
            ev = google.insert_event(calsync._token(acct), ev_body, send_updates=True, with_meet=video == "meet")
            m.update(google_event_id=ev["id"], link=ev.get("htmlLink"))
            if video == "meet":
                m.update(meet=ev.get("hangoutLink"), video="meet")
        except google.GoogleError as e:
            google_note = f"Saved here, but Google invites weren't sent: {e}"
    else:
        google_note = "Connect Google Calendar to send real calendar invites. For now people are told inside CommitmentOS."
    db.meetings.insert_one(m)
    when = f"{start_local.strftime('%a %d %b, %I:%M %p').replace(' 0', ' ')}"
    for u in people:
        if u != user["_id"]:
            notify.send(u, "meeting", f"{user['name']} invited you: \u201c{m['title']}\u201d", when + (" · optional" if u in opt_ids else ""), "/meetings")
    audit.record("meeting_scheduled", request, actor=user, detail=f"{m['title']} on {m['date']} {m['start']}")
    names = {u: p["name"] for u, p in people.items()}
    note = " ".join([*notes, google_note] if google_note else notes) or None
    return {"meeting": _public(m, names, user), "note": note, "clashes": clashes}


@router.get("")
def list_meetings(view: Literal["upcoming", "past"] = "upcoming", user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    now = datetime.now(timezone.utc)
    filt: dict = {"attendees.user_id": user["_id"], "status": "scheduled"}
    filt["end_utc"] = {"$gte": now} if view == "upcoming" else {"$lt": now}
    rows = list(db.meetings.find(filt).sort("start_utc", 1 if view == "upcoming" else -1).limit(100))
    ids = {a["user_id"] for m in rows for a in m["attendees"]} | {m["organizer_id"] for m in rows}
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": list(ids)}}, {"name": 1})}
    return {"items": [_public(m, names, user) for m in rows]}


class RespondIn(BaseModel):
    response: Literal["yes", "no", "maybe"]


@router.post("/{meeting_id}/respond")
def respond(meeting_id: str, body: RespondIn, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    m = db.meetings.find_one({"_id": meeting_id, "attendees.user_id": user["_id"], "status": "scheduled"})
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Meeting not found.")
    if m["organizer_id"] == user["_id"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "You're the organizer.")
    db.meetings.update_one({"_id": meeting_id, "attendees.user_id": user["_id"]}, {"$set": {"attendees.$.response": body.response}})
    word = {"yes": "will attend", "no": "can't attend", "maybe": "might attend"}[body.response]
    notify.send(m["organizer_id"], "meeting_reply", f"{user['name']} {word} \u201c{m['title']}\u201d", None, "/meetings")
    return {"ok": True}


@router.delete("/{meeting_id}")
def cancel(meeting_id: str, request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    m = db.meetings.find_one({"_id": meeting_id, "organizer_id": user["_id"], "status": "scheduled"})
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Meeting not found.")
    note = None
    if m.get("google_event_id"):
        acct = db.gmail_accounts.find_one({"user_id": user["_id"]})
        try:
            if not acct:
                raise google.GoogleError("Google is no longer connected")
            google.delete_event(calsync._token(acct), m["google_event_id"], send_updates=True)
        except google.GoogleError as e:
            note = f"Cancelled here, but the Google event couldn't be removed ({e}). Delete it in Google Calendar."
    if m.get("zoom_id"):
        from .. import zoom
        try:
            zoom.delete_meeting(m["zoom_id"])
        except (zoom.ZoomError, httpx.HTTPError) as e:
            note = ((note or "") + f" The Zoom meeting couldn't be cancelled ({e}); cancel it in Zoom.").strip()
    db.meetings.update_one({"_id": meeting_id}, {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc)}})
    for a in m["attendees"]:
        if a["user_id"] != user["_id"]:
            notify.send(a["user_id"], "meeting_cancelled", f"{user['name']} cancelled \u201c{m['title']}\u201d", f"{m['date']} {m['start']}", "/meetings")
    audit.record("meeting_cancelled", request, actor=user, detail=f"{m['title']} on {m['date']} {m['start']}")
    return {"ok": True, "note": note}


def meetings_between(user_id: str, start: str, end: str) -> list[dict]:
    """For the calendar page: meetings this person is in, without other people's details."""
    db = get_db()
    names = {}
    out = []
    for m in db.meetings.find({"attendees.user_id": user_id, "status": "scheduled", "date": {"$gte": start, "$lte": end}}):
        if m["organizer_id"] not in names:
            u = db.users.find_one({"_id": m["organizer_id"]}, {"name": 1})
            names[m["organizer_id"]] = u["name"] if u else "—"
        me = next(a for a in m["attendees"] if a["user_id"] == user_id)
        out.append({"id": m["_id"], "title": m["title"], "date": m["date"], "start": m["start"], "end": m["end"], "meet": m.get("meet"),
                    "organizer_name": names[m["organizer_id"]], "response": me.get("response"), "mine": m["organizer_id"] == user_id,
                    "in_google": bool(m.get("google_event_id"))})
    return out


def upcoming_for(user_id: str, limit: int = 4) -> list[dict]:
    now = datetime.now(timezone.utc)
    rows = get_db().meetings.find({"attendees.user_id": user_id, "status": "scheduled", "end_utc": {"$gte": now}}).sort("start_utc", 1).limit(limit)
    return [{"id": m["_id"], "title": m["title"], "date": m["date"], "start": m["start"], "end": m["end"], "meet": m.get("meet")} for m in rows]

