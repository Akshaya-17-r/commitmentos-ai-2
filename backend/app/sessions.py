"""Phase 17: server-side sessions. Each sign-in is a record (device, network, when), so people can see where
they're signed in and end any session; signing out ends it for real, not just in this browser."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Request

from .config import get_settings
from .db import get_db

TOUCH_EVERY = timedelta(minutes=5)


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def client_ip(request: Request | None) -> str:
    """The real address of the person. The web server on this computer passes requests on and
    adds the caller's address as the last X-Forwarded-For entry, so that header is trusted only
    when the request itself comes from this computer; anything a phone writes there itself
    sits earlier in the list and is ignored."""
    if request is None or request.client is None:
        return "unknown"
    peer = request.client.host
    fwd = request.headers.get("x-forwarded-for")
    from .config import get_settings
    if fwd and (peer in LOOPBACK or get_settings().trust_proxy):
        last = fwd.split(",")[-1].strip()
        if last:
            return last
    return peer


def _device(ua: str) -> str:
    ua = ua or ""
    browser = next((b for b in ("Edg", "Chrome", "Firefox", "Safari") if b in ua), "Browser")
    browser = {"Edg": "Edge"}.get(browser, browser)
    os_ = next((o for k, o in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "")
    return f"{browser} on {os_}" if os_ else browser


def create(user: dict, request: Request | None) -> str:
    sid = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    ua = request.headers.get("user-agent", "") if request else ""
    get_db().sessions.insert_one({"_id": hashlib.sha256(sid.encode()).hexdigest(), "user_id": user["_id"], "created_at": now, "last_seen_at": now,
                                  "expires_at": now + timedelta(hours=get_settings().session_hours), "ip": client_ip(request),
                                  "device": _device(ua), "revoked_at": None})
    return sid


def key(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()  # only a hash is stored, so a database copy can't be used to sign in


def valid(sid: str | None, user_id: str) -> bool:
    if not sid:
        return False
    db = get_db()
    s = db.sessions.find_one({"_id": key(sid)})
    now = datetime.now(timezone.utc)
    if not s or s["user_id"] != user_id or s.get("revoked_at") or _aware(s["expires_at"]) < now:
        return False
    if now - _aware(s["last_seen_at"]) > TOUCH_EVERY:
        db.sessions.update_one({"_id": s["_id"]}, {"$set": {"last_seen_at": now}})
    return True


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def revoke(sid: str | None) -> None:
    if sid:
        get_db().sessions.update_one({"_id": key(sid)}, {"$set": {"revoked_at": datetime.now(timezone.utc)}})


def revoke_all(user_id: str, except_sid: str | None = None) -> int:
    q: dict = {"user_id": user_id, "revoked_at": None}
    if except_sid:
        q["_id"] = {"$ne": key(except_sid)}
    return get_db().sessions.update_many(q, {"$set": {"revoked_at": datetime.now(timezone.utc)}}).modified_count


def list_for(user_id: str, current_sid: str | None) -> list[dict]:
    now = datetime.now(timezone.utc)
    cur = key(current_sid) if current_sid else None
    out = []
    for s in get_db().sessions.find({"user_id": user_id, "revoked_at": None}).sort("last_seen_at", -1):
        if _aware(s["expires_at"]) < now:
            continue
        out.append({"id": s["_id"][:16], "device": s["device"], "ip": s["ip"], "created_at": s["created_at"], "last_seen_at": s["last_seen_at"],
                    "current": s["_id"] == cur})
    return out


def revoke_by_prefix(user_id: str, prefix: str) -> bool:
    if len(prefix) < 16:
        return False
    s = get_db().sessions.find_one({"user_id": user_id, "revoked_at": None, "_id": {"$regex": f"^{prefix[:16]}"}})
    if not s:
        return False
    get_db().sessions.update_one({"_id": s["_id"]}, {"$set": {"revoked_at": datetime.now(timezone.utc)}})
    return True


# ---------------------------------------------------------------- per-network sign-in limits

def too_many_failures(request: Request | None) -> bool:
    s = get_settings()
    since = datetime.now(timezone.utc) - timedelta(minutes=s.ip_window_minutes)
    return get_db().login_failures.count_documents({"ip": client_ip(request), "at": {"$gte": since}}) >= s.ip_max_failures


def note_failure(request: Request | None, kind: str) -> None:
    get_db().login_failures.insert_one({"ip": client_ip(request), "kind": kind, "at": datetime.now(timezone.utc)})
