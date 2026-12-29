"""Go-live check: one small, real call to each service the app uses, with a plain answer and the fix for each.

Run it from the Integrations page (HR) or from a terminal:  python -m scripts.check_connections
Nothing here is faked. The report never contains secrets: tokens, keys and passwords are only ever said to be
"set" or "not set", and service answers are cut to a short reason.

A check is "ok", "fail", "warn" (works, but something needs attention) or "skip" (not set up, so not tried).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from . import ai, events, google, jira, notion, slack, teams, zoom
from .config import get_settings
from .db import get_db

REPORT = Path(__file__).resolve().parent.parent / "connection-report.json"


def _r(name: str, state: str, detail: str, fix: str | None = None, ms: float | None = None) -> dict:
    return {"name": name, "state": state, "detail": detail[:300], "fix": fix, "ms": round(ms) if ms is not None else None}


def _timed(fn):
    t = time.perf_counter()
    out = fn()
    return out, (time.perf_counter() - t) * 1000


def check_config() -> dict:
    s = get_settings()
    problems = []
    if len(s.jwt_secret) < 32:
        problems.append("JWT_SECRET is missing or too short")
    try:
        from .security import fernet_key
        Fernet(fernet_key(s.token_encryption_key))
    except (ValueError, TypeError):
        problems.append("TOKEN_ENCRYPTION_KEY is missing or not a valid key")
    if problems:
        return _r("Settings", "fail", "; ".join(problems) + ".", "Run setup.bat again: it creates both keys in backend\\.env without touching the rest.")
    roles = {r.strip() for r in s.require_2fa_roles.split(",") if r.strip()}
    if "hr" not in roles:
        return _r("Settings", "warn", f"Secrets are set. Two-step sign-in isn't required for HR, who can reset passwords and see everyone.",
                  "Each HR person turns it on under My profile, then set REQUIRE_2FA_ROLES=hr in backend\\.env.")
    return _r("Settings", "ok", f"Secrets are set; two-step sign-in is required for: {', '.join(sorted(roles))}. Time zone {s.timezone}.")


def check_mongo() -> dict:
    s = get_settings()
    where = "MongoDB Atlas" if s.mongodb_uri.startswith("mongodb+srv://") else ("local MongoDB" if "localhost" in s.mongodb_uri or "127.0.0.1" in s.mongodb_uri else "MongoDB")
    try:
        db = get_db()
        _, ms = _timed(lambda: db.client.admin.command("ping"))
        n = db.users.count_documents({})
        return _r("Database", "ok", f"Connected to {where}, database '{s.mongodb_db}', {n} people.", ms=ms)
    except Exception as e:  # noqa: BLE001
        fix = ("In Atlas: Network Access → add your current IP, and check the user and password in MONGODB_URI."
               if where == "MongoDB Atlas" else "Start MongoDB (Windows: Services → MongoDB Server → Start), or set MONGODB_URI to your Atlas address.")
        return _r("Database", "fail", f"Can't reach {where}: {type(e).__name__}.", fix)


def check_ai() -> list[dict]:
    s = get_settings()
    out = []
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    prov = ai._provider()  # noqa: SLF001
    if prov == "ollama":
        st = ai.status()
        if not st.get("ollama_running"):
            out.append(_r("AI · Ollama", "fail", f"Ollama isn't answering at {s.ollama_url}.", "Open the Ollama app (or run: ollama serve), then check again."))
        elif not st.get("ollama_has_model"):
            out.append(_r("AI · Ollama", "fail", f"Ollama is running but doesn't have '{s.ollama_model}'. It has: {', '.join(st['ollama_models'][:6]) or 'no models'}.",
                          f"Run: ollama pull {s.ollama_model}   (or set OLLAMA_MODEL to one you have)"))
        else:
            try:
                _, ms = _timed(lambda: ai._ollama_json('Reply with {"ok": true}', schema, 120))  # noqa: SLF001
                state = "ok" if ms < 30000 else "warn"
                out.append(_r("AI · Ollama", state, f"{s.ollama_model} answered in {ms / 1000:.1f} s.",
                              None if state == "ok" else "Slow answers make email reading lag. A smaller model (qwen3:4b) or GPU drivers may help.", ms))
            except ai.AIError as e:
                out.append(_r("AI · Ollama", "fail", str(e), "Check that the model runs: ollama run " + s.ollama_model))
    if prov == "gemini" or (prov == "ollama" and s.ai_fallback_to_gemini and s.gemini_api_key):
        label = "AI · Gemini" if prov == "gemini" else "AI · Gemini (fallback)"
        if not s.gemini_api_key:
            out.append(_r(label, "fail", "GEMINI_API_KEY is not set.", "Create a key at https://aistudio.google.com/apikey and put it in backend\\.env (never in chat)."))
        else:
            try:
                _, ms = _timed(lambda: ai._gemini_json('Reply with {"ok": true}', schema, 30))  # noqa: SLF001
                out.append(_r(label, "ok", f"{s.gemini_model} answered in {ms / 1000:.1f} s.", ms=ms))
            except ai.AIError as e:
                out.append(_r(label, "fail", str(e), "If the key was ever shared, make a new one and replace it in backend\\.env."))
    return out


def check_google() -> list[dict]:
    s = get_settings()
    if not (s.google_client_id and s.google_client_secret):
        return [_r("Google (Gmail + Calendar)", "skip", "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set.",
                   "Google Cloud Console → APIs & Services → Credentials → OAuth client (Web). Redirect URI: " + s.google_redirect_uri)]
    db = get_db()
    accts = list(db.gmail_accounts.find({}, {"user_id": 1, "email": 1, "refresh_token": 1, "last_error": 1, "last_sync_at": 1, "scopes": 1}))
    if not accts:
        return [_r("Google (Gmail + Calendar)", "warn", "Sign-in is set up, but no one has connected Gmail yet.", "Each person: Email page → Connect Gmail.")]
    ok, bad = 0, []
    for a in accts:
        try:
            google.access_token(google.decrypt(a["refresh_token"]))
            ok += 1
        except Exception as e:  # noqa: BLE001
            bad.append(f"{a.get('email', '?')}: {str(e)[:80]}")
    no_cal = sum(1 for a in accts if google.CALENDAR_SCOPE not in (a.get("scopes") or []))
    detail = f"{ok} of {len(accts)} connected Google accounts work." + (f" {no_cal} didn't allow Calendar." if no_cal else "")
    if bad:
        return [_r("Google (Gmail + Calendar)", "fail", detail + " Failing: " + "; ".join(bad[:3]), "Those people: Email page → Disconnect, then Connect Gmail again.")]
    return [_r("Google (Gmail + Calendar)", "warn" if no_cal else "ok", detail, "They can reconnect and tick Calendar." if no_cal else None)]


def check_jira() -> dict:
    s = get_settings()
    if not s.jira_configured:
        return _r("Jira", "skip", "JIRA_BASE_URL / JIRA_EMAIL / JIRA_API_TOKEN are not all set.",
                  "Create an API token at https://id.atlassian.com/manage-profile/security/api-tokens and put it in backend\\.env.")
    try:
        with jira._client() as c:  # noqa: SLF001
            me, ms = _timed(lambda: jira._check(c.get("/rest/api/3/myself")))  # noqa: SLF001
            found = jira._check(c.post("/rest/api/3/search/jql", json={"jql": s.jira_jql, "maxResults": 1, "fields": ["summary"]}))  # noqa: SLF001
        n = len(found.get("issues", []))
        if n == 0:
            return _r("Jira", "warn", f"Signed in as {me.get('displayName')}, but JIRA_JQL finds no issues.", "Check JIRA_JQL, e.g. project = COM AND statusCategory != Done", ms)
        return _r("Jira", "ok", f"Signed in as {me.get('displayName')}; JIRA_JQL finds issues.", ms=ms)
    except jira.JiraError as e:
        return _r("Jira", "fail", str(e), "JIRA_EMAIL must be the Atlassian account that made the token; JIRA_BASE_URL like https://yoursite.atlassian.net")
    except httpx.HTTPError as e:
        return _r("Jira", "fail", f"Can't reach {s.jira_base_url}: {type(e).__name__}.", "Check JIRA_BASE_URL and your internet connection.")


def check_slack() -> list[dict]:
    s = get_settings()
    if not s.slack_bot_token:
        return [_r("Slack", "skip", "SLACK_BOT_TOKEN is not set.", "See README → Slack and Teams → Set up Slack (create the app from slack/manifest.json).")]
    if not s.slack_configured:
        return [_r("Slack", "fail", "SLACK_BOT_TOKEN doesn't look like a bot token (it should start with xoxb-).", "Copy the Bot User OAuth Token from Install App.")]
    out = []
    try:
        me, ms = _timed(lambda: slack.call("auth.test"))
        n = get_db().users.count_documents({"slack_id": {"$nin": [None, ""]}, "active": True})
        out.append(_r("Slack · bot", "ok", f"Bot '{me.get('user')}' in workspace '{me.get('team')}'. {n} people found in Slack by email so far.", ms=ms))
    except (slack.SlackError, httpx.HTTPError) as e:
        out.append(_r("Slack · bot", "fail", str(e), "invalid_auth: copy the bot token again. not_authed: the token is empty."))
        return out
    if not s.slack_app_token:
        out.append(_r("Slack · /commitment and buttons", "warn", "SLACK_APP_TOKEN is not set, so /commitment, buttons and @mention reading are off.",
                      "Basic Information → App-Level Tokens → Generate (scope connections:write) → SLACK_APP_TOKEN."))
    elif not s.slack_socket:
        out.append(_r("Slack · /commitment and buttons", "fail", "SLACK_APP_TOKEN should start with xapp-.", "Use the App-Level Token, not the bot token."))
    else:
        try:
            slack.call("apps.connections.open", token=s.slack_app_token)
            live = slack.status.get("connected")
            out.append(_r("Slack · /commitment and buttons", "ok" if live else "warn",
                          "Socket Mode accepts the app token" + (" and the app is connected now." if live else ", but the app isn't connected yet."),
                          None if live else "Restart the backend; if it stays disconnected, check Socket Mode is on in the Slack app."))
        except (slack.SlackError, httpx.HTTPError) as e:
            out.append(_r("Slack · /commitment and buttons", "fail", str(e), "Turn on Socket Mode in the Slack app, and give the app token connections:write."))
    for label, chans in (("digest channel", [s.slack_digest_channel] if s.slack_digest_channel else []), ("reading channels", sorted(slack.read_channels()))):
        for ch in chans:
            try:
                info = slack.call("conversations.info", form={"channel": ch}).get("channel") or {}
                if not info.get("is_member"):
                    out.append(_r(f"Slack · {label}", "fail", f"The bot isn't in #{info.get('name')}.", f"In Slack, open #{info.get('name')} and type: /invite @CommitmentOS"))
                else:
                    out.append(_r(f"Slack · {label}", "ok", f"#{info.get('name')}: the bot is a member."))
            except (slack.SlackError, httpx.HTTPError) as e:
                out.append(_r(f"Slack · {label}", "fail", f"{ch}: {e}", "Use the channel ID (C…), not its name."))
    return out


def check_teams() -> list[dict]:
    s = get_settings()
    out = []
    if not s.teams_workflow_url:
        out.append(_r("Teams · messages", "skip", "TEAMS_WORKFLOW_URL is not set.", "See README → Set up Teams messages."))
    elif not s.teams_workflow_url.startswith("https://"):
        out.append(_r("Teams · messages", "fail", "TEAMS_WORKFLOW_URL should be the https address your Workflow gives you.", None))
    else:
        out.append(_r("Teams · messages", "warn", "The Workflow address is set. It isn't called here (that would post a message).",
                      "Integrations → Send me a test message, then check it arrived in Teams."))
    if not (s.ms_client_id and s.ms_client_secret):
        out.append(_r("Teams · reading chats", "skip", "MS_CLIENT_ID / MS_CLIENT_SECRET are not set.", "See README → Set up reading Teams chats."))
        return out
    accts = get_db().teams_accounts.count_documents({})
    if s.ms_tenant in ("organizations", "common", "consumers"):
        out.append(_r("Teams · reading chats", "warn", f"App ID and secret are set; {accts} people connected Teams. Microsoft can only confirm the secret for a specific tenant.",
                      "Set MS_TENANT to your Directory (tenant) ID from the app's Overview page, or test with My profile → Connect Teams."))
        return out
    try:
        with teams._client() as c:  # noqa: SLF001
            r, ms = _timed(lambda: c.post(f"https://login.microsoftonline.com/{s.ms_tenant}/oauth2/v2.0/token",
                                          data={"client_id": s.ms_client_id, "client_secret": s.ms_client_secret,
                                                "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"}))
    except httpx.HTTPError as e:
        out.append(_r("Teams · reading chats", "fail", f"Can't reach Microsoft: {type(e).__name__}.", None))
        return out
    err = "" if r.status_code == 200 else str(r.json().get("error_description", ""))
    if r.status_code == 200:
        out.append(_r("Teams · reading chats", "ok", f"Microsoft accepts the app ID and secret. {accts} people connected Teams.", ms=ms))
    elif "AADSTS7000215" in err or "AADSTS7000222" in err:
        out.append(_r("Teams · reading chats", "fail", "Microsoft says the client secret is wrong or expired.", "Copy the secret's Value (not its ID) into MS_CLIENT_SECRET, or make a new one."))
    elif "AADSTS700016" in err:
        out.append(_r("Teams · reading chats", "fail", "Microsoft doesn't know that app ID in this tenant.", "Check MS_CLIENT_ID and MS_TENANT."))
    elif "AADSTS90002" in err:
        out.append(_r("Teams · reading chats", "fail", "Microsoft doesn't know that tenant.", "MS_TENANT should be the Directory (tenant) ID from the app's Overview page."))
    else:
        out.append(_r("Teams · reading chats", "warn", "Microsoft answered: " + (err.split(chr(13))[0][:160] or f"HTTP {r.status_code}"), None))
    return out


def check_n8n() -> dict:
    s = get_settings()
    if not s.n8n_webhook_url:
        return _r("n8n", "skip", "N8N_WEBHOOK_URL is not set.", "Run: npx n8n, import n8n/commitmentos-events.json, activate it, and copy its webhook URL.")
    payload = {"id": "check", "event": "integration.check", "at": datetime.now(timezone.utc).isoformat(), "data": {"message": "Connection check"}}
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-CommitmentOS-Event": "integration.check"}
    if s.n8n_secret:
        headers["X-CommitmentOS-Signature"] = events.sign(body, s.n8n_secret)
    try:
        with httpx.Client(timeout=8, transport=events.transport) as c:
            r, ms = _timed(lambda: c.post(s.n8n_webhook_url, content=body, headers=headers))
    except httpx.HTTPError:
        return _r("n8n", "fail", f"Nothing answers at {s.n8n_webhook_url}.", "Start n8n (npx n8n) and make sure the workflow is active.")
    if r.status_code == 404:
        return _r("n8n", "fail", "n8n is running but the webhook isn't active.", "Open the workflow in n8n and switch it to Active (or use the /webhook-test/ URL while testing).", ms)
    if r.status_code >= 300:
        return _r("n8n", "fail", f"n8n answered HTTP {r.status_code}.", "Check the workflow's signature step uses the same N8N_SECRET.", ms)
    return _r("n8n", "ok", "n8n accepted a signed test event.", None if s.n8n_secret else "Set N8N_SECRET so n8n can check events are real.", ms)


def check_zoom() -> dict:
    if not zoom.configured():
        return _r("Zoom", "skip", "ZOOM_ACCOUNT_ID / ZOOM_CLIENT_ID / ZOOM_CLIENT_SECRET are not set.", "See README → More integrations → Zoom.")
    zoom._token.update(value=None, until=0)  # noqa: SLF001 - always ask Zoom afresh here
    try:
        tok, ms = _timed(zoom.token)
    except (zoom.ZoomError, httpx.HTTPError) as e:
        return _r("Zoom", "fail", str(e), "In the Zoom App Marketplace, check the Server-to-Server OAuth app is activated.")
    host = get_settings().zoom_host.strip()
    if not host:
        # Zoom's docs: Server-to-Server apps must name the host user; "me" is for user-level apps.
        return _r("Zoom", "warn", "Zoom accepts the credentials, but ZOOM_HOST is empty.",
                  "Set ZOOM_HOST in backend/.env to the email of the Zoom user who should host meetings (usually yours).", ms=ms)
    try:
        with httpx.Client(timeout=10, transport=zoom.transport) as c:
            r = c.get(f"https://api.zoom.us/v2/users/{host}", headers={"Authorization": f"Bearer {tok}"})
    except httpx.HTTPError as e:
        return _r("Zoom", "fail", f"Can't reach Zoom: {type(e).__name__}.", None)
    if r.status_code == 200:
        return _r("Zoom", "ok", f"Zoom accepts the credentials and meetings will be hosted by {host}.", ms=ms)
    if r.status_code == 404 or (r.status_code == 400 and "not exist" in r.text.lower()):
        return _r("Zoom", "fail", f"Zoom has no user {host} in this account.", "Set ZOOM_HOST to the email you sign in to Zoom with.")
    return _r("Zoom", "ok", "Zoom accepts the credentials. (To let this check confirm ZOOM_HOST, add the scope user:read:user:admin.)", ms=ms)


def check_notion() -> dict:
    s = get_settings()
    if not notion.configured():
        return _r("Notion", "skip", "NOTION_TOKEN / NOTION_PARENT_PAGE_ID are not set.", "See README → More integrations → Notion.")
    try:
        with httpx.Client(timeout=10, transport=notion.transport) as c:
            r, ms = _timed(lambda: c.get(f"{notion.API}/pages/{notion.parent_id()}", headers={"Authorization": f"Bearer {s.notion_token}", "Notion-Version": notion.VERSION}))
    except httpx.HTTPError as e:
        return _r("Notion", "fail", f"Can't reach Notion: {type(e).__name__}.", None)
    if r.status_code == 200:
        return _r("Notion", "ok", "The integration can see the parent page, so reports and project status can be sent there.", ms=ms)
    if r.status_code == 401:
        return _r("Notion", "fail", "Notion didn't accept NOTION_TOKEN.", "Copy the Internal Integration Secret again from notion.so/profile/integrations.")
    return _r("Notion", "fail", "The integration can't see the parent page.", "Open the page in Notion → ••• → Connections → add your integration; check NOTION_PARENT_PAGE_ID.")


def _safe(name: str, fn) -> list[dict]:
    """One check going wrong in an unexpected way is reported, never allowed to stop the others."""
    try:
        out = fn()
        return out if isinstance(out, list) else [out]
    except Exception as e:  # noqa: BLE001
        return [_r(name, "fail", f"The check itself failed: {type(e).__name__}.", "Run check.bat and send the line it prints, or try again.")]


def run(write: bool = True) -> dict:
    checks = _safe("Settings", check_config) + _safe("Database", check_mongo)
    if checks[1]["state"] == "ok":
        for name, fn in (("AI", check_ai), ("Google (Gmail + Calendar)", check_google), ("Jira", check_jira), ("Slack", check_slack),
                         ("Teams", check_teams), ("n8n", check_n8n), ("Zoom", check_zoom), ("Notion", check_notion)):
            checks += _safe(name, fn)
    count = {k: sum(1 for c in checks if c["state"] == k) for k in ("ok", "warn", "fail", "skip")}
    report = {"at": datetime.now(timezone.utc).isoformat(), "app_version": "3.16.0", "summary": count, "checks": checks}
    if write:
        REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
