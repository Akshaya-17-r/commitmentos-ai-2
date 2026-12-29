"""Connect Gmail, check it for new mail, and list the analysed emails."""
from __future__ import annotations


import logging
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse

from .. import audit, google, mailsync
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, current_user, ready_user
from ..models import iso

log = logging.getLogger("commitmentos")
router = APIRouter(prefix="/api", tags=["gmail"], dependencies=[Depends(csrf_guard)])


def _start_sync(user_id: str) -> None:
    threading.Thread(target=mailsync.sync_user, args=(user_id,), daemon=True, name=f"sync-{user_id[:6]}").start()


@router.get("/gmail/status")
def gmail_status(user: dict = Depends(ready_user)) -> dict:
    s = get_settings()
    db = get_db()
    acct = db.gmail_accounts.find_one({"user_id": user["_id"]})
    counts = {
        "emails": db.emails.count_documents({"user_id": user["_id"]}),
        "work_emails": db.emails.count_documents({"user_id": user["_id"], "is_work": True}),
        "waiting": db.emails.count_documents({"user_id": user["_id"], "status": {"$in": ["pending", "failed"]}}),
    }
    return {
        "gmail_configured": s.gmail_configured, "ai_configured": s.ai_configured,
        "missing": [k for k, ok in (("GOOGLE_CLIENT_ID", s.google_client_id), ("GOOGLE_CLIENT_SECRET", s.google_client_secret),
                                     ("TOKEN_ENCRYPTION_KEY", s.token_encryption_key), ("GEMINI_API_KEY", s.gemini_api_key)) if not ok],
        "redirect_uri": s.google_redirect_uri, "sync_minutes": s.gmail_sync_minutes,
        "connected": bool(acct) and google.GMAIL_SCOPE in acct.get("scopes", [google.GMAIL_SCOPE]),
        "google_connected": bool(acct),
        "calendar_connected": bool(acct) and google.CALENDAR_SCOPE in acct.get("scopes", []),
        "calendar_synced_at": iso(acct.get("cal_synced_at")) if acct else None, "calendar_error": acct.get("cal_error") if acct else None,
        "push_tasks": bool(acct and acct.get("push_tasks")), "push_leave": bool(acct and acct.get("push_leave", True)),
        "email": acct["email"] if acct else None,
        "connected_at": iso(acct.get("connected_at")) if acct else None,
        "last_sync_at": iso(acct.get("last_sync_at")) if acct else None,
        "last_error": acct.get("last_error") if acct else None,
        "syncing": mailsync._lock(user["_id"]).locked(), **counts,
    }


@router.post("/gmail/connect")
def gmail_connect(user: dict = Depends(ready_user)) -> dict:
    if not get_settings().gmail_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Gmail isn't set up on this server yet. Add the Google keys to backend/.env (see the README).")
    db = get_db()
    state = secrets.token_urlsafe(32)
    db.oauth_states.delete_many({"$or": [{"user_id": user["_id"]}, {"expires_at": {"$lt": datetime.now(timezone.utc)}}]})
    db.oauth_states.insert_one({"state": state, "user_id": user["_id"], "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10)})
    return {"url": google.auth_url(state, login_hint=user["email"])}


def _back(**params) -> RedirectResponse:
    return RedirectResponse(f"/email?{urlencode(params)}", status_code=303)


@router.get("/gmail/callback", include_in_schema=False)
def gmail_callback(request: Request, state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    db = get_db()
    saved = db.oauth_states.find_one_and_delete({"state": state}) if state else None
    try:
        user = current_user(request)
    except HTTPException:
        return _back(gmail_error=f"You were signed out during the Google step. Sign in at {get_settings().app_url} and connect again.")
    if error:
        return _back(gmail_error="Google access wasn't given, so Gmail is not connected." if error == "access_denied" else f"Google said: {error}")
    if not saved or saved["user_id"] != user["_id"] or saved["expires_at"] < datetime.now(timezone.utc) or not code:
        return _back(gmail_error="That Google sign-in link expired or wasn't yours. Please press Connect Gmail again.")
    try:
        tokens = google.exchange_code(code)
        granted = [sc for sc in (google.GMAIL_SCOPE, google.CALENDAR_SCOPE) if sc in tokens.get("scope", "").split()]
        if not granted:
            return _back(gmail_error="Please tick the boxes that let CommitmentOS read your Gmail and calendar, then try again.")
        refresh = tokens.get("refresh_token")
        if not refresh:
            return _back(gmail_error="Google didn't give lasting access. Remove CommitmentOS at myaccount.google.com/permissions and connect again.")
        address = google.profile_email(tokens["access_token"]).lower()
    except google.GoogleError as e:
        return _back(gmail_error=str(e))
    except httpx.HTTPError as e:  # no internet, a firewall or a proxy between this computer and Google
        log.warning("Gmail connect: couldn't reach Google: %s", type(e).__name__)
        return _back(gmail_error="Couldn't reach Google from this computer. Check the internet connection (or VPN/firewall) and try again.")
    except (KeyError, ValueError) as e:
        log.warning("Gmail connect: unexpected answer from Google: %s", type(e).__name__)
        return _back(gmail_error="Google sent an answer CommitmentOS couldn't read. Please press Connect Gmail again.")
    try:
        saved_token = google.encrypt(refresh)
    except google.GoogleError as e:
        return _back(gmail_error=str(e))
    now = datetime.now(timezone.utc)
    old = db.gmail_accounts.find_one({"user_id": user["_id"]})
    if old and old["email"] != address:  # a different Google account: start fresh
        db.emails.delete_many({"user_id": user["_id"]})
        db.calendar_events.delete_many({"user_id": user["_id"]})
    db.gmail_accounts.update_one({"user_id": user["_id"]}, {"$set": {
        "email": address, "refresh_token": saved_token, "connected_at": now, "last_error": None,
        "scopes": granted, "cal_error": None,
        **({"last_sync_at": None} if not old or old["email"] != address else {}),
    }, "$setOnInsert": {"_id": uuid.uuid4().hex}}, upsert=True)
    audit.record("gmail_connected", request, actor=user, target=user, detail=address)
    _start_sync(user["_id"])
    return _back(gmail="connected", calendar="1" if google.CALENDAR_SCOPE in granted else "0",
                 mail="1" if google.GMAIL_SCOPE in granted else "0")


@router.post("/gmail/sync", status_code=202)
def gmail_sync(user: dict = Depends(ready_user)) -> dict:
    if not get_db().gmail_accounts.find_one({"user_id": user["_id"]}, {"_id": 1}):
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Gmail first.")
    if mailsync._lock(user["_id"]).locked():
        return {"started": False, "message": "Already checking your inbox."}
    _start_sync(user["_id"])
    return {"started": True}


@router.post("/gmail/disconnect")
def gmail_disconnect(request: Request, user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    acct = db.gmail_accounts.find_one({"user_id": user["_id"]})
    if acct:
        try:
            google.revoke(google.decrypt(acct["refresh_token"]))
        except google.GoogleError:
            pass
        db.gmail_accounts.delete_one({"_id": acct["_id"]})
        db.emails.delete_many({"user_id": user["_id"]})
        db.calendar_events.delete_many({"user_id": user["_id"]})
        db.tasks.update_many({"user_id": user["_id"]}, {"$unset": {"google_event_id": ""}})
        db.leaves.update_many({"user_id": user["_id"]}, {"$unset": {"google_event_id": ""}})
        audit.record("gmail_disconnected", request, actor=user, target=user, detail=acct["email"])
    return {"ok": True}


@router.get("/emails")
def list_emails(view: str = Query(default="work", pattern="^(work|all|waiting)$"), user: dict = Depends(ready_user)) -> dict:
    filt: dict = {"user_id": user["_id"]}
    if view == "work":
        filt["is_work"] = True
    elif view == "waiting":
        filt["status"] = {"$in": ["pending", "failed"]}
    db = get_db()
    emails = list(db.emails.find(filt, {"body": 0}).sort("received_at", -1).limit(100))
    tasks: dict[str, list] = {}
    for t in db.tasks.find({"user_id": user["_id"], "email_id": {"$in": [e["_id"] for e in emails]}}, {"title": 1, "status": 1, "email_id": 1, "due_date": 1}):
        tasks.setdefault(t["email_id"], []).append({"id": t["_id"], "title": t["title"], "status": t["status"], "due_date": t.get("due_date")})
    return {"items": [{
        "id": e["_id"], "subject": e["subject"], "from_name": e["from_name"], "from_email": e["from_email"],
        "received_at": iso(e["received_at"]), "snippet": e.get("snippet"), "status": e["status"],
        "is_work": e.get("is_work"), "category": e.get("category"), "summary": e.get("summary"),
        "ai_error": e.get("ai_error"), "tasks": tasks.get(e["_id"], []),
        "source": e.get("source", "gmail"),
        # Gmail mail opens in Gmail; Outlook mail opens in Outlook (Outlook mail has no gmail_id).
        "gmail_url": f"https://mail.google.com/mail/u/0/#all/{e['gmail_id']}" if e.get("gmail_id") else None,
        "open_url": f"https://mail.google.com/mail/u/0/#all/{e['gmail_id']}" if e.get("gmail_id") else e.get("web_link"),
    } for e in emails]}


@router.post("/emails/{email_id}/retry")
def retry_email(email_id: str, user: dict = Depends(ready_user)) -> dict:
    r = get_db().emails.update_one({"_id": email_id, "user_id": user["_id"], "status": {"$in": ["pending", "failed"]}},
                                   {"$set": {"ai_attempts": 0, "status": "pending"}})
    if not r.matched_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email not found.")
    _start_sync(user["_id"])
    return {"ok": True}
