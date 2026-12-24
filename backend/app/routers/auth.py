"""Sign in with employee ID, email or phone; first-run HR setup; change password."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pymongo.errors import DuplicateKeyError

from pydantic import BaseModel, Field

from .. import audit, sessions
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, current_user, twofa_required
from ..models import ChangePasswordIn, LoginIn, SetupIn, public_user
from ..security import (SESSION_COOKIE, TWOFA_COOKIE, create_challenge_token, create_session_token, decode_session_token, hash_password,
                        new_totp_secret, normalize_phone, otpauth_uri, password_problem, recovery_codes, totp_check, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(csrf_guard)])
WRONG = "Wrong employee ID, email, phone or password."


def _set_session(response: Response, user: dict, request: Request | None = None) -> str:
    s = get_settings()
    sid = sessions.create(user, request)
    token = create_session_token(user["_id"], user["role"], user.get("token_version", 0), sid)
    response.set_cookie(SESSION_COOKIE, token, max_age=s.session_hours * 3600, httponly=True,
                        samesite="lax", secure=s.cookie_secure, path="/")
    return sid


def _sid(request: Request) -> str | None:
    claims = decode_session_token(request.cookies.get(SESSION_COOKIE) or "")
    return (claims or {}).get("sid")


def _me(user: dict) -> dict:
    db = get_db()
    ids = [i for i in (user.get("team_lead_id"), user.get("manager_id")) if i]
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": ids}}, {"name": 1})}
    out = public_user(user, names, full=True)
    enabled = bool((user.get("twofa") or {}).get("enabled"))
    out["twofa"] = {"enabled": enabled, "required": twofa_required(user)}
    out["must_setup_2fa"] = twofa_required(user) and not enabled
    return out


@router.get("/status")
def setup_status() -> dict:
    """The login page asks this to decide whether to show first-run setup."""
    return {"needs_setup": get_db().users.count_documents({}, limit=1) == 0}


@router.post("/setup", status_code=201)
def setup(body: SetupIn, request: Request, response: Response) -> dict:
    db = get_db()
    if db.users.count_documents({}, limit=1):
        raise HTTPException(status.HTTP_409_CONFLICT, "Setup is already done. Please sign in.")
    if problem := password_problem(body.password):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    now = datetime.now(timezone.utc)
    user = {
        "_id": uuid.uuid4().hex, "employee_id": body.employee_id, "name": body.name.strip(),
        "email": body.email.lower(), "phone": normalize_phone(body.phone), "role": "hr",
        "department": body.department.strip(), "designation": body.designation.strip(),
        "team_lead_id": None, "manager_id": None, "joined_on": None, "active": True,
        "password_hash": hash_password(body.password), "must_change_password": False,
        "token_version": 0, "failed_logins": 0, "locked_until": None,
        "created_at": now, "updated_at": now, "last_login_at": now,
    }
    if user["phone"] is None:
        user.pop("phone")
    db.users.insert_one(user)
    audit.record("setup", request, actor=user, target=user)
    _set_session(response, user, request)
    return _me(user)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response) -> dict:
    s = get_settings()
    db = get_db()
    ident = body.identifier.strip()
    ors: list[dict] = [{"employee_id": ident.upper()}, {"email": ident.lower()}]
    if phone := normalize_phone(ident):
        if len(phone) >= 7:
            ors.append({"phone": phone})
    if sessions.too_many_failures(request):
        audit.record("login_throttled", request, detail="Too many wrong sign-ins from this network")
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong sign-ins from this network. Wait 15 minutes and try again.")
    user = db.users.find_one({"$or": ors})
    now = datetime.now(timezone.utc)

    if not user:
        sessions.note_failure(request, "password")
        audit.record("login_failed", request, detail=f"Unknown sign-in: {ident[:40]}")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, WRONG)
    if not user.get("active", True):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is deactivated. Please contact HR.")
    if user.get("locked_until") and user["locked_until"] > now:
        mins = max(1, int((user["locked_until"] - now).total_seconds() // 60) + 1)
        raise HTTPException(status.HTTP_423_LOCKED, f"Too many wrong attempts. Try again in {mins} minutes, or ask HR to reset your password.")

    if not verify_password(body.password, user["password_hash"]):
        failed = user.get("failed_logins", 0) + 1
        update: dict = {"failed_logins": failed}
        if failed >= s.max_failed_logins:
            update = {"failed_logins": 0, "locked_until": now + timedelta(minutes=s.lockout_minutes)}
            audit.record("account_locked", request, target=user)
        db.users.update_one({"_id": user["_id"]}, {"$set": update})
        sessions.note_failure(request, "password")
        audit.record("login_failed", request, target=user)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, WRONG)

    if (user.get("twofa") or {}).get("enabled"):
        jti = uuid.uuid4().hex
        db.twofa_challenges.insert_one({"_id": jti, "user_id": user["_id"], "attempts": 0, "expires_at": now + timedelta(minutes=5)})
        response.set_cookie(TWOFA_COOKIE, create_challenge_token(user["_id"], user.get("token_version", 0), jti), max_age=300, httponly=True,
                            samesite="strict", secure=s.cookie_secure, path="/api/auth")
        return {"needs_2fa": True}
    return _finish_login(user, request, response)


def _finish_login(user: dict, request: Request, response: Response, method: str = "password") -> dict:
    now = datetime.now(timezone.utc)
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"failed_logins": 0, "locked_until": None, "last_login_at": now}})
    user["last_login_at"] = now
    audit.record("login", request, actor=user, detail=None if method == "password" else f"with {method}")
    _set_session(response, user, request)
    return _me(user)


class TwoFactorIn(BaseModel):
    code: str = Field(default="", max_length=12)
    recovery_code: str = Field(default="", max_length=20)


@router.post("/2fa/verify")
def twofa_verify(body: TwoFactorIn, request: Request, response: Response) -> dict:
    """Second step of signing in: a code from the authenticator app, or one recovery code."""
    db = get_db()
    claims = decode_session_token(request.cookies.get(TWOFA_COOKIE) or "")
    ch = db.twofa_challenges.find_one({"_id": (claims or {}).get("jti")}) if claims and claims.get("use") == "2fa" else None
    if not ch:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again: the code step timed out.")
    user = db.users.find_one({"_id": ch["user_id"]})
    if not user or not user.get("active", True) or user.get("token_version", 0) != claims.get("ver"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again.")
    if ch["attempts"] >= 5:
        db.twofa_challenges.delete_one({"_id": ch["_id"]})
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong codes. Sign in again.")
    tf = user.get("twofa") or {}
    from ..google import GoogleError, decrypt
    ok, method = False, "authenticator code"
    if body.code:
        try:
            secret = decrypt(tf["secret"])
        except GoogleError as e:
            raise HTTPException(status.HTTP_409_CONFLICT, "Your authenticator can't be checked because TOKEN_ENCRYPTION_KEY in backend/.env "
                                "was changed. Put the old key back, or use a recovery code.") from e
        step = totp_check(secret, body.code, tf.get("last_step"))
        if step is not None:
            db.users.update_one({"_id": user["_id"]}, {"$set": {"twofa.last_step": step}})
            ok = True
    elif body.recovery_code:
        rc = body.recovery_code.strip().lower()
        for h in tf.get("recovery_hashes", []):
            if verify_password(rc, h):
                db.users.update_one({"_id": user["_id"]}, {"$pull": {"twofa.recovery_hashes": h}})
                ok, method = True, "a recovery code"
                break
    if not ok:
        db.twofa_challenges.update_one({"_id": ch["_id"]}, {"$inc": {"attempts": 1}})
        sessions.note_failure(request, "2fa")
        audit.record("login_failed", request, target=user, detail="Wrong two-step code")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code isn't right. Check your authenticator app's time is correct.")
    db.twofa_challenges.delete_one({"_id": ch["_id"]})
    response.delete_cookie(TWOFA_COOKIE, path="/api/auth")
    out = _finish_login(user, request, response, method)
    if method == "a recovery code":
        out["recovery_left"] = len(db.users.find_one({"_id": user["_id"]})["twofa"].get("recovery_hashes", []))
    return out


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    sessions.revoke(_sid(request))  # really ends the session, not just this browser's cookie
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(current_user)) -> dict:
    return _me(user)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response, user: dict = Depends(current_user)) -> dict:
    if not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is not correct.")
    if problem := password_problem(body.new_password):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a password different from the current one.")
    ver = user.get("token_version", 0) + 1
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {
        "password_hash": hash_password(body.new_password), "must_change_password": False,
        "token_version": ver, "updated_at": datetime.now(timezone.utc)}})
    user.update(must_change_password=False, token_version=ver)
    audit.record("password_changed", request, actor=user)
    sessions.revoke_all(user["_id"])
    _set_session(response, user, request)  # other devices are signed out; this one stays signed in
    return _me(user)


# ---------------------------------------------------------------- managing two-step sign-in

@router.get("/2fa")
def twofa_status(user: dict = Depends(current_user)) -> dict:
    tf = user.get("twofa") or {}
    return {"enabled": bool(tf.get("enabled")), "required": twofa_required(user), "enabled_at": tf.get("enabled_at"),
            "recovery_left": len(tf.get("recovery_hashes", []))}


@router.post("/2fa/setup")
def twofa_setup(user: dict = Depends(current_user)) -> dict:
    """Start: a new secret for the authenticator app. Nothing changes until a code from it is confirmed."""
    from ..google import encrypt
    if (user.get("twofa") or {}).get("enabled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already on. Turn it off first to move it to a new phone.")
    secret = new_totp_secret()
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"twofa_pending": {"secret": encrypt(secret), "at": datetime.now(timezone.utc)}}})
    return {"secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "uri": otpauth_uri(secret, f"{user['employee_id']} ({user['email']})")}


class CodeIn(BaseModel):
    code: str = Field(max_length=12)


@router.post("/2fa/enable")
def twofa_enable(body: CodeIn, request: Request, user: dict = Depends(current_user)) -> dict:
    from ..google import decrypt, encrypt
    pend = user.get("twofa_pending")
    if not pend or datetime.now(timezone.utc) - (pend["at"] if pend["at"].tzinfo else pend["at"].replace(tzinfo=timezone.utc)) > timedelta(minutes=15):
        raise HTTPException(status.HTTP_409_CONFLICT, "Start again: scan a new code.")
    secret = decrypt(pend["secret"])
    step = totp_check(secret, body.code)
    if step is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That code isn't right. Type the 6 digits the app shows now.")
    codes = recovery_codes()
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"twofa": {"enabled": True, "secret": encrypt(secret), "last_step": step,
                                                                          "enabled_at": datetime.now(timezone.utc), "recovery_hashes": [hash_password(c) for c in codes]}},
                                                     "$unset": {"twofa_pending": ""}})
    audit.record("twofa_enabled", request, actor=user)
    return {"enabled": True, "recovery_codes": codes}


class DisableIn(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field(max_length=12)


@router.post("/2fa/disable")
def twofa_disable(body: DisableIn, request: Request, user: dict = Depends(current_user)) -> dict:
    from ..google import decrypt
    tf = user.get("twofa") or {}
    if not tf.get("enabled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already off.")
    if twofa_required(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role must use two-step sign-in. To change phones, ask HR to reset it.")
    if not verify_password(body.password, user["password_hash"]) or totp_check(decrypt(tf["secret"]), body.code, tf.get("last_step")) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your password or code isn't right.")
    get_db().users.update_one({"_id": user["_id"]}, {"$unset": {"twofa": ""}})
    audit.record("twofa_disabled", request, actor=user)
    return {"enabled": False}


@router.post("/2fa/recovery-codes")
def twofa_new_codes(body: CodeIn, request: Request, user: dict = Depends(current_user)) -> dict:
    from ..google import decrypt
    tf = user.get("twofa") or {}
    if not tf.get("enabled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Turn on two-step sign-in first.")
    step = totp_check(decrypt(tf["secret"]), body.code, tf.get("last_step"))
    if step is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code isn't right.")
    codes = recovery_codes()
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"twofa.recovery_hashes": [hash_password(c) for c in codes], "twofa.last_step": step}})
    audit.record("twofa_codes_renewed", request, actor=user)
    return {"recovery_codes": codes}


# ---------------------------------------------------------------- sessions

@router.get("/sessions")
def my_sessions(request: Request, user: dict = Depends(current_user)) -> dict:
    return {"items": sessions.list_for(user["_id"], _sid(request))}


@router.delete("/sessions/{session_id}")
def end_session(session_id: str, request: Request, user: dict = Depends(current_user)) -> dict:
    if not sessions.revoke_by_prefix(user["_id"], session_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    audit.record("session_ended", request, actor=user)
    return {"ok": True}


@router.post("/sessions/sign-out-others")
def sign_out_others(request: Request, user: dict = Depends(current_user)) -> dict:
    n = sessions.revoke_all(user["_id"], except_sid=_sid(request))
    audit.record("signed_out_elsewhere", request, actor=user, detail=f"{n} session(s)")
    return {"ended": n}


def duplicate_message(err: DuplicateKeyError) -> str:
    text = str(err)
    for field, label in (("employee_id", "employee ID"), ("email", "email"), ("phone", "phone number")):
        if field in text:
            return f"Another employee already has this {label}."
    return "An employee with these details already exists."
