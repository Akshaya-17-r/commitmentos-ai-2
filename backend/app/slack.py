"""Phase 12: Slack.

- Messages: notifications go to the person as a Slack DM (found by their work email), with buttons where an
  action makes sense (approve leave, hand over work, confirm what the assistant proposed).
- Socket Mode: the app opens an outgoing websocket to Slack (apps.connections.open), so /commitment,
  button clicks and messages reach a localhost app with no public URL.
- Reading: messages in chosen channels that @mention people go through the same LangGraph pipeline as email.
- Asking: /commitment <question>, or a DM to the bot, is answered by the assistant as that person.
Calls go to slack.com/api with the bot token from backend/.env; tokens are never logged or sent to the browser.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from . import chatops
from .config import get_settings
from .db import get_db

log = logging.getLogger(__name__)
API = "https://slack.com/api/"
transport: httpx.BaseTransport | None = None  # tests swap in a fake Slack
sync_mode = False  # tests send DMs inline instead of in a thread
status = {"connected": None, "last_error": None, "last_event_at": None}
MENTION = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>")


class SlackError(Exception):
    pass


def _client() -> httpx.Client:
    return httpx.Client(timeout=15, transport=transport)


def call(method: str, *, token: str | None = None, form: dict | None = None, body: dict | None = None) -> dict:
    """One Web API call. `form` for reads (url-encoded), `body` for writes (JSON)."""
    tok = token or get_settings().slack_bot_token
    headers = {"Authorization": f"Bearer {tok}"}
    with _client() as c:
        r = c.post(API + method, headers=headers, data=form, json=body)
    if r.status_code == 429:
        raise SlackError("Slack is rate-limiting us; try again in a minute.")
    data = r.json()
    if not data.get("ok"):
        raise SlackError(f"Slack {method}: {data.get('error', 'failed')}")
    return data


def esc(s: str | None) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- people

def slack_id(user: dict) -> str | None:
    """The person's Slack user ID, looked up once by work email and remembered; a miss is retried daily."""
    if user.get("slack_id"):
        return user["slack_id"]
    checked = user.get("slack_checked_at")
    if checked and datetime.now(timezone.utc) - (checked if checked.tzinfo else checked.replace(tzinfo=timezone.utc)) < timedelta(days=1):
        return None
    db = get_db()
    try:
        sid = call("users.lookupByEmail", form={"email": user["email"]})["user"]["id"]
    except SlackError as e:
        if "users_not_found" not in str(e):
            status["last_error"] = str(e)
        sid = None
    db.users.update_one({"_id": user["_id"]}, {"$set": {"slack_id": sid, "slack_checked_at": datetime.now(timezone.utc)}})
    return sid


def user_for(slack_user: str) -> dict | None:
    """The app user behind a Slack user: by remembered ID, else by the Slack profile's email."""
    db = get_db()
    u = db.users.find_one({"slack_id": slack_user, "active": True})
    if u:
        return u
    try:
        email = (call("users.info", form={"user": slack_user})["user"].get("profile") or {}).get("email")
    except SlackError:
        return None
    if not email:
        return None
    u = db.users.find_one({"email": email.lower(), "active": True})
    if u:
        db.users.update_one({"_id": u["_id"]}, {"$set": {"slack_id": slack_user, "slack_checked_at": datetime.now(timezone.utc)}})
        u["slack_id"] = slack_user
    return u


# ---------------------------------------------------------------- messages out

def blocks(title: str, body: str | None = None, link: str | None = None, buttons: list[dict] | None = None) -> list[dict]:
    s = get_settings()
    out: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{esc(title)}*" + (f"\n{esc(body)}" if body else "")}}]
    els = [{"type": "button", "action_id": b["id"], "text": {"type": "plain_text", "text": b["text"][:75]}, **({"style": b["style"]} if b.get("style") else {})}
           for b in (buttons or [])[:5]]
    if link:
        els.append({"type": "button", "action_id": "cos_open", "text": {"type": "plain_text", "text": "Open CommitmentOS"}, "url": s.app_url.rstrip("/") + link})
    if els:
        out.append({"type": "actions", "elements": els})
    return out


def dm(user: dict, title: str, body: str | None = None, link: str | None = None, buttons: list[dict] | None = None) -> bool:
    if not chatops.wants(user, "slack"):
        return False
    sid = slack_id(user)
    if not sid:
        return False
    call("chat.postMessage", body={"channel": sid, "text": title, "blocks": blocks(title, body, link, buttons), "unfurl_links": False})
    return True


def send_dm_later(user: dict, title: str, body: str | None, link: str | None, buttons: list[dict] | None) -> None:
    def run() -> None:
        try:
            dm(user, title, body, link, buttons)
        except (SlackError, httpx.HTTPError) as e:
            status["last_error"] = str(e)
            log.warning("Slack DM failed: %s", e)
    if sync_mode:
        run()
    else:
        threading.Thread(target=run, daemon=True).start()


def post_digest() -> bool:
    s = get_settings()
    title, lines = chatops.digest()
    call("chat.postMessage", body={"channel": s.slack_digest_channel, "text": title, "unfurl_links": False,
                                   "blocks": [{"type": "header", "text": {"type": "plain_text", "text": title[:150]}},
                                              {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)[:2900]}},
                                              {"type": "context", "elements": [{"type": "mrkdwn", "text": f"<{s.app_url}|Open CommitmentOS>"}]}]})
    return True


def _reply(response_url: str, text: str, actions: list[dict] | None = None, replace: bool = False) -> None:
    """Answer a slash command or button through its response_url (only visible to that person)."""
    payload: dict = {"response_type": "ephemeral", "text": text, "replace_original": replace}
    if actions:
        payload["blocks"] = [{"type": "section", "text": {"type": "mrkdwn", "text": esc(text)[:2900]}}] + _proposal_blocks(actions)
    if not response_url.startswith("https://hooks.slack.com/"):
        log.warning("Ignoring a response_url that isn't Slack's")
        return
    with _client() as c:
        c.post(response_url, json=payload)


def _proposal_blocks(actions: list[dict]) -> list[dict]:
    out = []
    for a in actions[:3]:
        out.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Proposed:* {esc(a['summary'])}"}})
        out.append({"type": "actions", "elements": [
            {"type": "button", "action_id": f"cos_confirm:{a['id']}", "style": "primary", "text": {"type": "plain_text", "text": "Do it"}},
            {"type": "button", "action_id": f"cos_cancel:{a['id']}", "text": {"type": "plain_text", "text": "Cancel"}}]})
    return out


# ---------------------------------------------------------------- what Slack sends us (Socket Mode envelopes)

def handle(envelope: dict) -> None:
    kind, p = envelope.get("type"), envelope.get("payload") or {}
    status["last_event_at"] = datetime.now(timezone.utc).isoformat()
    if kind == "slash_commands":
        user = user_for(p.get("user_id", ""))
        if not user:
            return _reply(p.get("response_url", ""), "I can't find you in CommitmentOS. Your Slack email must match your CommitmentOS email.")
        text = (p.get("text") or "").strip()
        if not text:
            return _reply(p.get("response_url", ""), "Ask me anything about your work, e.g. `/commitment what's due this week?`")
        reply, actions = chatops.assistant_answer(user, text)
        return _reply(p.get("response_url", ""), reply, actions)
    if kind == "interactive" and p.get("type") == "block_actions":
        user = user_for((p.get("user") or {}).get("id", ""))
        for a in p.get("actions", []):
            if a.get("action_id", "").startswith("cos_") and a["action_id"] != "cos_open":
                msg = chatops.act(user, a["action_id"]) if user else "I can't find you in CommitmentOS."
                if p.get("response_url"):
                    _reply(p["response_url"], msg, replace=False)
        return
    if kind == "events_api":
        ev = p.get("event") or {}
        if ev.get("type") != "message" or ev.get("subtype") or ev.get("bot_id") or not ev.get("text"):
            return
        if ev.get("channel_type") == "im":
            return _dm_question(ev)
        if ev.get("channel") in read_channels():
            return _read_channel_message(ev)


def read_channels() -> set[str]:
    return {c.strip() for c in get_settings().slack_read_channels.split(",") if c.strip()}


def _dm_question(ev: dict) -> None:
    user = user_for(ev.get("user", ""))
    if not user:
        call("chat.postMessage", body={"channel": ev["channel"], "text": "I can't find you in CommitmentOS. Your Slack email must match your CommitmentOS email."})
        return
    reply, actions = chatops.assistant_answer(user, ev["text"])
    call("chat.postMessage", body={"channel": ev["channel"], "text": reply[:3000], "thread_ts": ev.get("thread_ts"),
                                   "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": esc(reply)[:2900]}}] + _proposal_blocks(actions)})


def _read_channel_message(ev: dict) -> int:
    """A message that @mentions people becomes tasks for each mentioned person who is in the app."""
    author = user_for(ev.get("user", ""))
    mentioned = [m for m in dict.fromkeys(MENTION.findall(ev["text"])) if m != ev.get("user")]
    if not mentioned:
        return 0
    names = {}
    for m in mentioned:
        u = user_for(m)
        if u:
            names[m] = u
    text = MENTION.sub(lambda mm: "@" + (names[mm.group(1)]["name"] if mm.group(1) in names else "someone"), ev["text"])
    try:
        link = call("chat.getPermalink", form={"channel": ev["channel"], "message_ts": ev["ts"]}).get("permalink")
    except SlackError:
        link = None
    where = f"#{_channel_name(ev['channel'])}"
    sent = datetime.fromtimestamp(float(ev.get("ts", time.time())), tz=timezone.utc)
    made = 0
    for u in names.values():
        if not chatops.wants(u, "slack"):
            continue
        made += chatops.ingest("slack", f"{ev['channel']}:{ev['ts']}", u, text=text, from_name=author["name"] if author else "A colleague",
                               from_email=author["email"] if author else "", where=where, link=link, sent_at=sent)
    return made


_names: dict[str, str] = {}


def _channel_name(cid: str) -> str:
    if cid not in _names:
        try:
            _names[cid] = call("conversations.info", form={"channel": cid})["channel"]["name"]
        except SlackError:
            _names[cid] = cid
    return _names[cid]


# ---------------------------------------------------------------- Socket Mode connection

class SocketLoop(threading.Thread):
    """Keeps one Socket Mode connection open; reconnects with back-off. Each event is acknowledged at once
    (Slack wants an ack within 3 s) and handled in its own thread."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="slack-socket")
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        from websockets.sync.client import connect
        wait = 2
        while not self._stop.is_set():
            try:
                url = call("apps.connections.open", token=get_settings().slack_app_token)["url"]
                with connect(url, open_timeout=15, close_timeout=5) as ws:
                    status.update(connected=True, last_error=None)
                    wait = 2
                    while not self._stop.is_set():
                        try:
                            raw = ws.recv(timeout=30)
                        except TimeoutError:
                            continue
                        env = json.loads(raw)
                        if env.get("type") == "disconnect":
                            break
                        if env.get("envelope_id"):
                            ack: dict = {"envelope_id": env["envelope_id"]}
                            if env.get("type") == "slash_commands":
                                ack["payload"] = {"response_type": "ephemeral", "text": "Thinking…"}
                            ws.send(json.dumps(ack))
                            threading.Thread(target=self._safe, args=(env,), daemon=True).start()
            except Exception as e:  # noqa: BLE001 - keep the loop alive whatever happens
                status.update(connected=False, last_error=str(e)[:300])
                log.warning("Slack Socket Mode: %s (retrying in %ss)", e, wait)
            self._stop.wait(wait)
            wait = min(wait * 2, 120)
        status["connected"] = False

    @staticmethod
    def _safe(env: dict) -> None:
        try:
            handle(env)
        except Exception as e:  # noqa: BLE001
            status["last_error"] = str(e)[:300]
            log.exception("Slack event failed")
