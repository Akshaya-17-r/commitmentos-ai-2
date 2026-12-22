"""Sign in with employee ID, email or phone; first-run HR setup; change password."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pymongo.errors import DuplicateKeyError

from .. import audit
from ..config import get_settings
from ..db import get_db
from ..deps import csrf_guard, current_user
from ..models import ChangePasswordIn, LoginIn, SetupIn, public_user
from ..security import (SESSION_COOKIE, create_session_token, hash_password, normalize_phone, password_problem,
                        verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(csrf_guard)])
WRONG = "Wrong employee ID, email, phone or password."


def _set_session(response: Response, user: dict) -> None:
    s = get_settings()
    token = create_session_token(user["_id"], user["role"], user.get("token_version", 0))
    response.set_cookie(SESSION_COOKIE, token, max_age=s.session_hours * 3600, httponly=True,
                        samesite="lax", secure=s.cookie_secure, path="/")


def _me(user: dict) -> dict:
    db = get_db()
    ids = [i for i in (user.get("team_lead_id"), user.get("manager_id")) if i]
    names = {u["_id"]: u["name"] for u in db.users.find({"_id": {"$in": ids}}, {"name": 1})}
    return public_user(user, names, full=True)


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
    _set_session(response, user)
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
    user = db.users.find_one({"$or": ors})
    now = datetime.now(timezone.utc)

    if not user:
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
        audit.record("login_failed", request, target=user)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, WRONG)

    db.users.update_one({"_id": user["_id"]}, {"$set": {"failed_logins": 0, "locked_until": None, "last_login_at": now}})
    user["last_login_at"] = now
    audit.record("login", request, actor=user)
    _set_session(response, user)
    return _me(user)


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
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
    _set_session(response, user)  # other devices are signed out; this one stays signed in
    return _me(user)


def duplicate_message(err: DuplicateKeyError) -> str:
    text = str(err)
    for field, label in (("employee_id", "employee ID"), ("email", "email"), ("phone", "phone number")):
        if field in text:
            return f"Another employee already has this {label}."
    return "An employee with these details already exists."
