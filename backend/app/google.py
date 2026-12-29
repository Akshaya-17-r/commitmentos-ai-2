"""Google sign-in (OAuth 2.0), the Gmail API and the Calendar API, called over plain HTTPS.

Gmail is read-only. Calendar access lets the app read events and add or change
the events it created itself. Refresh tokens are stored encrypted.
"""
from __future__ import annotations

import base64
import html
import re
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"  # Phase 16: only files this app creates, never the rest of Drive
SCOPES = f"{GMAIL_SCOPE} {CALENDAR_SCOPE}"
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

# Tests replace this with httpx.MockTransport; it is None in normal use.
transport: httpx.BaseTransport | None = None


class GoogleError(Exception):
    """A problem talking to Google, with a message that is safe to show the user."""


def _client() -> httpx.Client:
    return httpx.Client(timeout=20, transport=transport)


def _fernet() -> Fernet:
    try:
        from .security import fernet_key
        return Fernet(fernet_key(get_settings().token_encryption_key))
    except (ValueError, TypeError) as e:
        raise GoogleError("TOKEN_ENCRYPTION_KEY in backend/.env is missing or not a valid key, so connections can't be saved. "
                          "Run setup.bat again (it creates the key without touching your other settings), then restart.") from e


def encrypt(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise GoogleError("The saved Gmail connection can't be read (the encryption key changed). Please connect Gmail again.") from e


def auth_url(state: str, login_hint: str | None = None) -> str:
    s = get_settings()
    params = {
        "client_id": s.google_client_id, "redirect_uri": s.google_redirect_uri, "response_type": "code",
        "scope": SCOPES + (f" {DRIVE_SCOPE}" if s.google_drive_enabled else ""), "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state,
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{AUTH_URL}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    s = get_settings()
    with _client() as c:
        r = c.post(TOKEN_URL, data={"code": code, "client_id": s.google_client_id, "client_secret": s.google_client_secret,
                                    "redirect_uri": s.google_redirect_uri, "grant_type": "authorization_code"})
    if r.status_code != 200:
        raise GoogleError(f"Google refused the sign-in ({_google_reason(r)}).")
    return r.json()


def access_token(refresh_token: str) -> str:
    s = get_settings()
    with _client() as c:
        r = c.post(TOKEN_URL, data={"refresh_token": refresh_token, "client_id": s.google_client_id,
                                    "client_secret": s.google_client_secret, "grant_type": "refresh_token"})
    if r.status_code != 200:
        reason = _google_reason(r)
        if "invalid_grant" in reason:
            raise GoogleError("Google access was removed or has expired. Please connect Gmail again.")
        raise GoogleError(f"Couldn't refresh Gmail access ({reason}).")
    return r.json()["access_token"]


def revoke(refresh_token: str) -> None:
    try:
        with _client() as c:
            c.post(REVOKE_URL, data={"token": refresh_token})
    except httpx.HTTPError:
        pass  # disconnecting locally still works


def _google_reason(r: httpx.Response) -> str:
    try:
        body = r.json()
        err = body.get("error")
        if isinstance(err, dict):
            return err.get("message") or err.get("status") or str(r.status_code)
        return str(err or r.status_code)
    except ValueError:
        return f"HTTP {r.status_code}"


def _get(c: httpx.Client, token: str, path: str, params: dict | None = None) -> dict:
    r = c.get(f"{GMAIL}{path}", params=params, headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise GoogleError(f"Gmail returned an error ({_google_reason(r)}).")
    return r.json()


def profile_email(token: str) -> str:
    with _client() as c:
        return _get(c, token, "/profile")["emailAddress"]


def list_message_ids(token: str, query: str, limit: int) -> list[str]:
    ids: list[str] = []
    page = None
    with _client() as c:
        while len(ids) < limit:
            params = {"q": query, "maxResults": min(100, limit - len(ids))}
            if page:
                params["pageToken"] = page
            data = _get(c, token, "/messages", params)
            ids += [m["id"] for m in data.get("messages", [])]
            page = data.get("nextPageToken")
            if not page:
                break
    return ids


def get_message(token: str, msg_id: str) -> dict:
    with _client() as c:
        m = _get(c, token, f"/messages/{msg_id}", {"format": "full"})
    headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
    sender_name, sender_email = parseaddr(headers.get("from", ""))
    try:
        received = parsedate_to_datetime(headers["date"]).astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        received = datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, timezone.utc)
    return {
        "gmail_id": m["id"], "thread_id": m.get("threadId"),
        "subject": headers.get("subject", "(no subject)")[:300],
        "from_name": sender_name or sender_email, "from_email": sender_email.lower(),
        "to": headers.get("to", "")[:500], "cc": headers.get("cc", "")[:500],
        "received_at": received, "snippet": html.unescape(m.get("snippet", ""))[:400],
        "labels": m.get("labelIds", []), "body": body_text(m.get("payload", {}))[:8000],
        # mailing lists and bulk senders: skipped before the AI (see pipeline.triage)
        "bulk": "list-unsubscribe" in headers or headers.get("precedence", "").lower() in ("bulk", "list", "junk"),
    }


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _strip_html(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return html.unescape(s)


def body_text(payload: dict) -> str:
    """Plain-text body of a message: the text/plain part, else text/html with tags removed."""
    plain, htm = [], []

    def walk(p: dict) -> None:
        mime = p.get("mimeType", "")
        data = p.get("body", {}).get("data")
        if p.get("filename"):
            return  # attachments are not read
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            htm.append(_strip_html(_decode(data)))
        for part in p.get("parts", []) or []:
            walk(part)

    walk(payload)
    text = "\n".join(plain) if plain else "\n".join(htm)
    # Drop quoted earlier messages in replies, which repeat old requests.
    text = re.split(r"\n(?:On .{5,200} wrote:|-----Original Message-----|From: .+\nSent: )", text, maxsplit=1)[0]
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))
    text = text.replace("\xa0", " ").replace("\u200b", "")
    text = "\n".join(line.strip() for line in re.sub(r"[ \t]+", " ", text).splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---- Google Calendar ------------------------------------------------------

def list_events(token: str, time_min: datetime, time_max: datetime) -> list[dict]:
    out: list[dict] = []
    page = None
    with _client() as c:
        while True:
            params = {"timeMin": time_min.isoformat(), "timeMax": time_max.isoformat(), "singleEvents": "true",
                      "orderBy": "startTime", "maxResults": 250, "showDeleted": "false"}
            if page:
                params["pageToken"] = page
            r = c.get(CAL, params=params, headers={"Authorization": f"Bearer {token}"})
            if r.status_code != 200:
                raise GoogleError(f"Google Calendar returned an error ({_google_reason(r)}).")
            data = r.json()
            out += data.get("items", [])
            page = data.get("nextPageToken")
            if not page or len(out) >= 1000:
                return out


def _cal(method: str, token: str, path: str = "", body: dict | None = None, params: dict | None = None) -> dict:
    with _client() as c:
        r = c.request(method, CAL + path, json=body, params=params, headers={"Authorization": f"Bearer {token}"})
    if r.status_code in (404, 410) and method == "DELETE":
        return {}
    if r.status_code not in (200, 204):
        raise GoogleError(f"Google Calendar returned an error ({_google_reason(r)}).")
    return r.json() if r.content else {}


def insert_event(token: str, body: dict, send_updates: bool = False, with_meet: bool = False) -> dict:
    params = {}
    if send_updates:
        params["sendUpdates"] = "all"
    if with_meet:
        params["conferenceDataVersion"] = 1
    return _cal("POST", token, "", body, params or None)


def patch_event(token: str, event_id: str, body: dict) -> dict:
    return _cal("PATCH", token, f"/{event_id}", body)


def delete_event(token: str, event_id: str, send_updates: bool = False) -> None:
    _cal("DELETE", token, f"/{event_id}", None, {"sendUpdates": "all"} if send_updates else None)


def drive_upload(token: str, name: str, data: bytes, mime: str, convert_to: str | None = None) -> dict:
    """Upload one file to the person's Drive (drive.file scope). With `convert_to`, Google converts it,
    e.g. an .xlsx into a Google Sheet. Returns id, name and the link to open it."""
    import json as _json
    import uuid as _uuid
    meta = {"name": name, **({"mimeType": convert_to} if convert_to else {})}
    boundary = _uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{_json.dumps(meta)}\r\n"
            f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--".encode()
    with _client() as c:
        r = c.post("https://www.googleapis.com/upload/drive/v3/files", params={"uploadType": "multipart", "fields": "id,name,webViewLink"},
                   content=body, headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/related; boundary={boundary}"})
    if r.status_code == 403:
        raise GoogleError("Google Drive isn't allowed. On the Email page, disconnect Google and connect again, ticking Drive.")
    if r.status_code >= 300:
        raise GoogleError(f"Google Drive didn't take the file ({_google_reason(r)}).")
    return r.json()
