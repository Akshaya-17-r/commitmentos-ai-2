"""Who is calling, and are they allowed to."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status

from .db import get_db
from .security import SESSION_COOKIE, decode_session_token

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def csrf_guard(request: Request) -> None:
    """Changing requests must carry a header a plain HTML form cannot send (blocks cross-site form posts)."""
    if request.method not in SAFE_METHODS and request.headers.get("x-requested-with") != "CommitmentOS":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing request header.")


def current_user(request: Request) -> dict:
    from . import sessions
    token = request.cookies.get(SESSION_COOKIE)
    claims = decode_session_token(token) if token else None
    if not claims or claims.get("use") != "session":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    user = get_db().users.find_one({"_id": claims["sub"]})
    # A deactivated account, a password reset, signing out, or ending the session elsewhere ends it here too.
    if (not user or not user.get("active", True) or user.get("token_version", 0) != claims.get("ver")
            or not sessions.valid(claims.get("sid"), user["_id"])):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Please sign in again.")
    return user


def twofa_required(user: dict) -> bool:
    from .config import get_settings
    roles = {r.strip() for r in get_settings().require_2fa_roles.split(",") if r.strip()}
    return user.get("role") in roles


def ready_user(user: dict = Depends(current_user)) -> dict:
    """Signed in, not waiting to replace a temporary password, and (if the role needs it) using two-step sign-in."""
    if user.get("must_change_password"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please change your temporary password first.")
    if twofa_required(user) and not (user.get("twofa") or {}).get("enabled"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please set up two-step sign-in first.")
    return user


def require_roles(*roles: str) -> Callable[[dict], dict]:
    def checker(user: dict = Depends(ready_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have access to this.")
        return user
    return checker
