"""Phase 12: Slack and Teams settings for each person, Microsoft sign-in for Teams chats, and HR test buttons."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from .. import audit, slack, teams
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from ..google import encrypt

router = APIRouter(prefix="/api", tags=["chat"])
guarded = [Depends(csrf_guard)]
hr_only = require_roles("hr")


def _me(user: dict) -> dict:
    s = get_settings()
    acct = get_db().teams_accounts.find_one({"_id": user["_id"]}) or {}
    prefs = user.get("chat_prefs") or {}
    return {
        "slack": {"available": s.slack_configured, "found": bool(user.get("slack_id")), "on": prefs.get("slack", True),
                  "commands": s.slack_socket},
        "teams": {"messages": bool(s.teams_workflow_url), "reading": s.teams_graph_configured, "on": prefs.get("teams", True),
                  "connected": bool(acct), "account": acct.get("email"), "last_sync": acct.get("last_sync"), "last_error": acct.get("last_error"),
                  "features": [f for f in ("chat", "mail", "calendar") if acct and teams.granted(acct, f)],
                  "offered": [f.strip() for f in s.ms_features.split(",") if f.strip() in teams.FEATURE_SCOPES]},
    }


@router.get("/chat/me")
def chat_me(user: dict = Depends(ready_user)) -> dict:
    s = get_settings()
    if s.slack_configured and not user.get("slack_id"):
        try:
            slack.slack_id(user)  # find the person in Slack by email (once a day at most)
            user = get_db().users.find_one({"_id": user["_id"]})
        except (slack.SlackError, httpx.HTTPError):
            pass
    return _me(user)


class PrefsIn(BaseModel):
    slack: bool | None = None
    teams: bool | None = None


@router.put("/chat/me/prefs", dependencies=guarded)
def set_prefs(body: PrefsIn, user: dict = Depends(ready_user)) -> dict:
    upd = {f"chat_prefs.{k}": v for k, v in body.model_dump().items() if v is not None}
    if upd:
        get_db().users.update_one({"_id": user["_id"]}, {"$set": upd})
    return _me(get_db().users.find_one({"_id": user["_id"]}))


# ---------------------------------------------------------------- Microsoft sign-in for reading Teams chats

@router.post("/teams/connect", dependencies=guarded)
def teams_connect(user: dict = Depends(ready_user)) -> dict:
    if not get_settings().teams_graph_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Ask HR to add MS_CLIENT_ID and MS_CLIENT_SECRET to backend/.env.")
    db = get_db()
    state = secrets.token_urlsafe(32)
    db.oauth_states.delete_many({"$or": [{"user_id": user["_id"], "kind": "teams"}, {"expires_at": {"$lt": datetime.now(timezone.utc)}}]})
    db.oauth_states.insert_one({"state": state, "user_id": user["_id"], "kind": "teams", "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10)})
    return {"url": teams.auth_url(state)}


def _back(**params) -> RedirectResponse:
    return RedirectResponse(f"/profile?{urlencode(params)}", status_code=303)


@router.get("/teams/callback", include_in_schema=False)
def teams_callback(request: Request, background: BackgroundTasks, state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    db = get_db()
    saved = db.oauth_states.find_one_and_delete({"state": state, "kind": "teams"}) if state else None
    if not saved or (saved["expires_at"] if saved["expires_at"].tzinfo else saved["expires_at"].replace(tzinfo=timezone.utc)) < datetime.now(timezone.utc):
        return _back(teams="error", reason="The sign-in link expired. Try again.")
    if error or not code:
        return _back(teams="error", reason="Microsoft sign-in was cancelled.")
    try:
        tok = teams.exchange(code)
        me = teams.graph(tok["access_token"], "/me", {"$select": "id,mail,userPrincipalName,displayName"})
    except (teams.TeamsError, httpx.HTTPError) as e:
        return _back(teams="error", reason=str(e)[:200])
    if not tok.get("refresh_token"):
        return _back(teams="error", reason="Microsoft didn't give offline access. Check the app's permissions.")
    user = db.users.find_one({"_id": saved["user_id"]})
    db.teams_accounts.update_one({"_id": saved["user_id"]}, {"$set": {
        "ms_user_id": me["id"], "email": me.get("mail") or me.get("userPrincipalName"), "refresh_token": encrypt(tok["refresh_token"]),
        "scopes": tok.get("scope", ""), "mail_synced_at": None,
        "connected_at": datetime.now(timezone.utc), "last_error": None}}, upsert=True)
    audit.record("teams_connected", request, actor=user, target=user, detail=me.get("mail") or me.get("userPrincipalName"))
    background.add_task(teams.sync_user, user)
    return _back(teams="connected")


@router.post("/teams/sync", dependencies=guarded)
def teams_sync(user: dict = Depends(ready_user)) -> dict:
    if not get_db().teams_accounts.find_one({"_id": user["_id"]}):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Connect Teams first.")
    return teams.sync_user(user)


@router.post("/teams/disconnect", dependencies=guarded)
def teams_disconnect(request: Request, user: dict = Depends(ready_user)) -> dict:
    get_db().teams_accounts.delete_one({"_id": user["_id"]})
    audit.record("teams_disconnected", request, actor=user, target=user)
    return {"ok": True}


# ---------------------------------------------------------------- HR: test messages and the digest

@router.post("/chat/test", dependencies=guarded)
def chat_test(user: dict = Depends(hr_only)) -> dict:
    """Send a test message to yourself on each channel that's set up, and say exactly what happened."""
    s = get_settings()
    out: dict = {}
    if s.slack_configured:
        try:
            out["slack"] = "sent" if slack.dm(user, "CommitmentOS test message", "If you can read this, Slack messages work.", "/integrations") \
                else "not sent: your email wasn't found in Slack, or you turned Slack off on My profile"
        except (slack.SlackError, httpx.HTTPError) as e:
            out["slack"] = f"failed: {e}"
    if s.teams_workflow_url:
        try:
            teams.dm(user, "CommitmentOS test message", "If you can read this, Teams messages work.", "/integrations")
            out["teams"] = "sent to your Teams Workflow (check that it posted to you)"
        except (teams.TeamsError, httpx.HTTPError) as e:
            out["teams"] = f"failed: {e}"
    if not out:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Neither Slack nor Teams is set up in backend/.env yet.")
    return out


@router.post("/chat/digest", dependencies=guarded)
def chat_digest_now(user: dict = Depends(hr_only)) -> dict:
    s = get_settings()
    out: dict = {}
    if s.slack_configured and s.slack_digest_channel:
        try:
            out["slack"] = "posted" if slack.post_digest() else "not posted"
        except (slack.SlackError, httpx.HTTPError) as e:
            out["slack"] = f"failed: {e}"
    if s.teams_workflow_url:
        try:
            out["teams"] = "posted" if teams.post_digest() else "not posted"
        except (teams.TeamsError, httpx.HTTPError) as e:
            out["teams"] = f"failed: {e}"
    if not out:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Set SLACK_DIGEST_CHANNEL or TEAMS_WORKFLOW_URL in backend/.env first.")
    return out
