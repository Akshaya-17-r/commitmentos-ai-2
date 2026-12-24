"""Phase 12: Microsoft Teams.

- Messages and digests: posted to a Teams Workflow (Power Automate, "When a Teams webhook request is received").
  Each post carries `kind` ("dm" or "digest"), `recipient` (the person's work email for a DM) and an Adaptive Card,
  so one flow can send DMs from the Flow bot and digests to a channel. No Azure bot and no public URL.
- Reading chats: each person signs in with Microsoft (delegated Chat.Read). New messages from others in their
  chats go through the same LangGraph pipeline as email. Refresh tokens are encrypted, like Google's.
- Asking the assistant from inside Teams would need a bot with a public endpoint, which this localhost app
  doesn't have, so in Teams the assistant is reached through the app (or Slack).
"""
from __future__ import annotations

import html
import logging
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from . import chatops
from .config import get_settings
from .db import get_db
from .google import decrypt, encrypt

log = logging.getLogger(__name__)
GRAPH = "https://graph.microsoft.com/v1.0"
FEATURE_SCOPES = {"chat": "Chat.Read", "mail": "Mail.Read", "calendar": "Calendars.Read"}


def scopes() -> str:
    """Only what HR switched on in MS_FEATURES is asked for (least access)."""
    feats = [f.strip() for f in get_settings().ms_features.split(",") if f.strip() in FEATURE_SCOPES]
    return " ".join(["offline_access", "User.Read", *[FEATURE_SCOPES[f] for f in feats]])


def granted(acct: dict, feature: str) -> bool:
    """Accounts connected before Phase 16 only allowed chats."""
    have = (acct.get("scopes") or "Chat.Read").lower()
    return FEATURE_SCOPES[feature].lower() in have
transport: httpx.BaseTransport | None = None  # tests swap in fake Microsoft and Workflow endpoints
sync_mode = False
status = {"last_error": None, "last_post_at": None}


class TeamsError(Exception):
    pass


def _client() -> httpx.Client:
    return httpx.Client(timeout=20, transport=transport)


# ---------------------------------------------------------------- Workflow (messages out)

def card(title: str, body: str | None = None, link: str | None = None, lines: list[str] | None = None) -> dict:
    s = get_settings()
    items: list[dict] = [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True}]
    if body:
        items.append({"type": "TextBlock", "text": body, "wrap": True})
    for ln in lines or []:
        items.append({"type": "TextBlock", "text": ln.replace("*", "**", 2) if ln.startswith("*") else ln, "wrap": True, "spacing": "Small"})
    actions = [{"type": "Action.OpenUrl", "title": "Open CommitmentOS", "url": s.app_url.rstrip("/") + (link or "/")}]
    return {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "version": "1.4", "body": items, "actions": actions}


def post_workflow(kind: str, content: dict, recipient: str | None = None) -> None:
    url = get_settings().teams_workflow_url
    if not url.startswith("https://"):
        raise TeamsError("TEAMS_WORKFLOW_URL must be the https URL your Teams Workflow gives you.")
    payload = {"type": "message", "kind": kind, "recipient": recipient,
               "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": content}]}
    with _client() as c:
        r = c.post(url, json=payload)
    if r.status_code >= 300:
        raise TeamsError(f"Teams Workflow answered {r.status_code}.")
    status["last_post_at"] = datetime.now(timezone.utc).isoformat()


def dm(user: dict, title: str, body: str | None = None, link: str | None = None) -> bool:
    if not chatops.wants(user, "teams"):
        return False
    post_workflow("dm", card(title, body, link), recipient=user["email"])
    return True


def send_dm_later(user: dict, title: str, body: str | None, link: str | None) -> None:
    def run() -> None:
        try:
            dm(user, title, body, link)
        except (TeamsError, httpx.HTTPError) as e:
            status["last_error"] = str(e)
            log.warning("Teams message failed: %s", e)
    if sync_mode:
        run()
    else:
        threading.Thread(target=run, daemon=True).start()


def post_digest() -> bool:
    title, lines = chatops.digest()
    post_workflow("digest", card(title, lines=[ln.replace("*", "") for ln in lines]))
    return True


# ---------------------------------------------------------------- Microsoft sign-in (Graph, delegated)

def _authority() -> str:
    return f"https://login.microsoftonline.com/{get_settings().ms_tenant}/oauth2/v2.0"


def auth_url(state: str) -> str:
    s = get_settings()
    return f"{_authority()}/authorize?" + urlencode({"client_id": s.ms_client_id, "response_type": "code", "redirect_uri": s.ms_redirect_uri,
                                                      "response_mode": "query", "scope": scopes(), "state": state, "prompt": "select_account"})


def _token(data: dict) -> dict:
    s = get_settings()
    with _client() as c:
        r = c.post(f"{_authority()}/token", data={"client_id": s.ms_client_id, "client_secret": s.ms_client_secret, "scope": scopes(), **data})
    out = r.json()
    if r.status_code != 200 or "access_token" not in out:
        raise TeamsError(f"Microsoft sign-in failed: {out.get('error_description', out.get('error', r.status_code))}"[:300])
    return out


def exchange(code: str) -> dict:
    return _token({"grant_type": "authorization_code", "code": code, "redirect_uri": get_settings().ms_redirect_uri})


def graph(token: str, path: str, params: dict | None = None) -> dict:
    with _client() as c:
        r = c.get(path if path.startswith("https://") else GRAPH + path, params=params, headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 401:
        raise TeamsError("Microsoft sign-in expired. Connect Teams again.")
    if r.status_code >= 300:
        raise TeamsError(f"Microsoft Graph {path}: {r.status_code}")
    return r.json()


def access_token(acct: dict) -> str:
    out = _token({"grant_type": "refresh_token", "refresh_token": decrypt(acct["refresh_token"])})
    if out.get("refresh_token"):  # Microsoft rotates refresh tokens
        get_db().teams_accounts.update_one({"_id": acct["_id"]}, {"$set": {"refresh_token": encrypt(out["refresh_token"])}})
    return out["access_token"]


TAG = re.compile(r"<[^>]+>")


def text_of(body: dict) -> str:
    c = body.get("content") or ""
    if body.get("contentType") == "html":
        c = TAG.sub(" ", c.replace("<br>", "\n").replace("</p>", "\n"))
    return re.sub(r"[ \t]+", " ", html.unescape(c)).strip()


def sync_user(user: dict) -> dict:
    """Everything the person allowed: Teams chats, Outlook mail and Outlook calendar (Phase 16)."""
    db = get_db()
    acct = db.teams_accounts.find_one({"_id": user["_id"]})
    out = {"chats": 0, "messages": 0, "tasks_created": 0, "emails": 0, "events": None, "error": None}
    if not acct:
        return out
    if granted(acct, "chat"):
        out.update(_sync_chats(user, acct))
    else:
        out["tok"] = None
    tok = out.pop("tok", None)
    if out["error"]:
        return out
    try:
        if granted(acct, "mail") or granted(acct, "calendar"):
            tok = tok or access_token(acct)
        if granted(acct, "mail"):
            out["emails"] = sync_mail(user, acct, tok)
            from .mailsync import analyse_pending
            r = analyse_pending(user)
            out["tasks_created"] += r["tasks_created"]
            if r["error"]:
                out["error"] = r["error"]
        if granted(acct, "calendar"):
            out["events"] = sync_calendar(user, tok)
        db.teams_accounts.update_one({"_id": user["_id"]}, {"$set": {"last_sync": datetime.now(timezone.utc), "last_error": out["error"]}})
    except (TeamsError, httpx.HTTPError) as e:
        out["error"] = str(e)
        db.teams_accounts.update_one({"_id": user["_id"]}, {"$set": {"last_error": str(e)[:300]}})
    return out


def _sync_chats(user: dict, acct: dict) -> dict:
    """Read new messages from others in the person's Teams chats since the last sync (first time: 2 days)."""
    db = get_db()
    out = {"chats": 0, "messages": 0, "tasks_created": 0, "error": None, "tok": None}
    since = acct.get("last_sync") or (datetime.now(timezone.utc) - timedelta(days=2))
    since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
    started = datetime.now(timezone.utc)
    try:
        tok = access_token(acct)
        out["tok"] = tok
        chats = graph(tok, "/me/chats", {"$expand": "lastMessagePreview", "$top": "50"}).get("value", [])
        for ch in chats:
            last = ((ch.get("lastMessagePreview") or {}).get("createdDateTime"))
            if not last or _dt(last) <= since:
                continue
            out["chats"] += 1
            msgs = graph(tok, f"/chats/{ch['id']}/messages", {"$top": "20", "$orderby": "createdDateTime desc"}).get("value", [])
            for m in msgs:
                if m.get("messageType") != "message" or m.get("deletedDateTime") or _dt(m["createdDateTime"]) <= since:
                    continue
                sender = ((m.get("from") or {}).get("user") or {})
                if not sender or sender.get("id") == acct.get("ms_user_id"):
                    continue  # only what others asked of this person
                text = text_of(m.get("body") or {})
                if len(text) < 3:
                    continue
                out["messages"] += 1
                where = ch.get("topic") or ("a group chat" if ch.get("chatType") == "group" else "a chat")
                out["tasks_created"] += chatops.ingest("teams", f"{ch['id']}:{m['id']}", user, text=text, from_name=sender.get("displayName") or "A colleague",
                                                       where=where, link=ch.get("webUrl"), sent_at=_dt(m["createdDateTime"]))
        db.teams_accounts.update_one({"_id": user["_id"]}, {"$set": {"last_sync": started, "last_error": None}})
    except (TeamsError, httpx.HTTPError) as e:
        out["error"] = str(e)
        db.teams_accounts.update_one({"_id": user["_id"]}, {"$set": {"last_error": str(e)[:300]}})
    return out


# ---------------------------------------------------------------- Outlook mail and calendar (Phase 16)

def graph_get(token: str, path: str, params: dict | None = None, prefer: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if prefer:
        headers["Prefer"] = prefer
    with _client() as c:
        r = c.get(path if path.startswith("https://") else GRAPH + path, params=params, headers=headers)
    if r.status_code == 401:
        raise TeamsError("Microsoft sign-in expired. Connect Microsoft 365 again.")
    if r.status_code == 403:
        raise TeamsError("Microsoft didn't allow this. Connect Microsoft 365 again and accept the new permissions.")
    if r.status_code >= 300:
        raise TeamsError(f"Microsoft Graph {path}: {r.status_code}")
    return r.json()


def sync_mail(user: dict, acct: dict, tok: str) -> int:
    """New Outlook inbox mail since the last read (first time: 3 days) goes into the same email pipeline as Gmail."""
    db = get_db()
    since = acct.get("mail_synced_at") or (datetime.now(timezone.utc) - timedelta(days=3))
    since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
    started = datetime.now(timezone.utc)
    me = (acct.get("email") or "").lower()
    data = graph_get(tok, "/me/mailFolders/inbox/messages", {
        "$filter": f"receivedDateTime ge {since.strftime('%Y-%m-%dT%H:%M:%SZ')}", "$orderby": "receivedDateTime desc", "$top": "25",
        "$select": "id,conversationId,subject,from,toRecipients,ccRecipients,receivedDateTime,bodyPreview,body,internetMessageHeaders,isDraft,webLink"},
        prefer='outlook.body-content-type="text"')
    new = 0
    for m in data.get("value", []):
        if m.get("isDraft") or db.emails.find_one({"user_id": user["_id"], "outlook_id": m["id"]}, {"_id": 1}):
            continue
        frm = ((m.get("from") or {}).get("emailAddress") or {})
        if (frm.get("address") or "").lower() == me:
            continue
        heads = {h["name"].lower(): h["value"] for h in (m.get("internetMessageHeaders") or [])}
        addrs = lambda k: ", ".join(r["emailAddress"].get("address", "") for r in (m.get(k) or []))[:500]  # noqa: E731
        db.emails.insert_one({
            "_id": uuid.uuid4().hex, "user_id": user["_id"], "source": "outlook", "outlook_id": m["id"], "thread_id": m.get("conversationId"),
            "subject": (m.get("subject") or "(no subject)")[:300], "from_name": frm.get("name") or frm.get("address") or "",
            "from_email": (frm.get("address") or "").lower(), "to": addrs("toRecipients"), "cc": addrs("ccRecipients"),
            "received_at": _dt(m["receivedDateTime"]), "snippet": (m.get("bodyPreview") or "")[:400], "labels": [],
            "web_link": m.get("webLink") if str(m.get("webLink") or "").startswith("https://") else None,
            "body": ((m.get("body") or {}).get("content") or "")[:8000],
            "bulk": "list-unsubscribe" in heads or heads.get("precedence", "").lower() in ("bulk", "list", "junk"),
            "status": "pending", "ai_attempts": 0, "fetched_at": started})
        new += 1
    db.teams_accounts.update_one({"_id": user["_id"]}, {"$set": {"mail_synced_at": started}})
    return new


def sync_calendar(user: dict, tok: str) -> int:
    """Outlook events from 7 days back to 60 ahead, stored like Google's, so load, meetings and the calendar use them.
    Titles stay private to the person, as with Google."""
    from zoneinfo import ZoneInfo
    db = get_db()
    zone = ZoneInfo(get_settings().timezone)
    now = datetime.now(timezone.utc)
    lo, hi = now - timedelta(days=7), now + timedelta(days=60)
    data = graph_get(tok, "/me/calendarView", {"startDateTime": lo.strftime("%Y-%m-%dT%H:%M:%SZ"), "endDateTime": hi.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                               "$top": "250", "$select": "id,subject,start,end,isAllDay,showAs,location,webLink,isCancelled,responseStatus,onlineMeeting"},
                     prefer='outlook.timezone="UTC"')
    docs = []
    for ev in data.get("value", []):
        if ev.get("isCancelled") or ((ev.get("responseStatus") or {}).get("response") == "declined"):
            continue
        s_utc = _dt(ev["start"]["dateTime"][:19] + "Z")
        e_utc = _dt(ev["end"]["dateTime"][:19] + "Z")
        s_loc, e_loc = s_utc.astimezone(zone), e_utc.astimezone(zone)
        all_day = bool(ev.get("isAllDay"))
        end_date = (e_loc - timedelta(days=1)).date() if all_day and e_loc.date() > s_loc.date() else e_loc.date()
        docs.append({"_id": uuid.uuid4().hex, "user_id": user["_id"], "source": "outlook", "google_id": f"ms:{ev['id']}",
                     "title": (ev.get("subject") or "(no title)")[:200], "start_date": s_loc.date().isoformat(), "start_time": None if all_day else s_loc.strftime("%H:%M"),
                     "end_date": end_date.isoformat(), "end_time": None if all_day else e_loc.strftime("%H:%M"), "all_day": all_day,
                     "start_utc": s_utc, "end_utc": e_utc, "location": ((ev.get("location") or {}).get("displayName") or "")[:200] or None,
                     "link": ev.get("webLink"), "meet": (ev.get("onlineMeeting") or {}).get("joinUrl"),
                     "busy": ev.get("showAs") not in ("free", "workingElsewhere"), "created_by_app": None})
    db.calendar_events.delete_many({"user_id": user["_id"], "source": "outlook"})
    if docs:
        db.calendar_events.insert_many(docs)
    return len(docs)


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class TeamsLoop(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="teams-sync")
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        mins = get_settings().teams_sync_minutes
        while not self._stop.wait(max(1, mins) * 60):
            db = get_db()
            for acct in list(db.teams_accounts.find({}, {"_id": 1})):
                u = db.users.find_one({"_id": acct["_id"], "active": True})
                if u and chatops.wants(u, "teams"):
                    try:
                        sync_user(u)
                    except Exception:  # noqa: BLE001
                        log.exception("Teams sync failed")
