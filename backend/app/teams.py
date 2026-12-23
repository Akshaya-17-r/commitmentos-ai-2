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
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from . import chatops
from .config import get_settings
from .db import get_db
from .google import decrypt, encrypt

log = logging.getLogger(__name__)
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = "offline_access User.Read Chat.Read"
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
                                                      "response_mode": "query", "scope": SCOPES, "state": state, "prompt": "select_account"})


def _token(data: dict) -> dict:
    s = get_settings()
    with _client() as c:
        r = c.post(f"{_authority()}/token", data={"client_id": s.ms_client_id, "client_secret": s.ms_client_secret, "scope": SCOPES, **data})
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
    """Read new messages from others in the person's Teams chats since the last sync (first time: 2 days)."""
    db = get_db()
    acct = db.teams_accounts.find_one({"_id": user["_id"]})
    out = {"chats": 0, "messages": 0, "tasks_created": 0, "error": None}
    if not acct:
        return out
    since = acct.get("last_sync") or (datetime.now(timezone.utc) - timedelta(days=2))
    since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
    started = datetime.now(timezone.utc)
    try:
        tok = access_token(acct)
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
