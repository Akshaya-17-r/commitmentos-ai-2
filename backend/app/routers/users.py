"""HR manages employee accounts. Everyone else gets a directory scoped to their role."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pymongo.errors import DuplicateKeyError

from .. import audit
from ..db import get_db
from ..deps import csrf_guard, ready_user, require_roles
from ..models import ROLE_LABELS, StatusIn, UserCreateIn, UserUpdateIn, public_user
from ..security import hash_password, normalize_phone, temporary_password
from .auth import duplicate_message

router = APIRouter(prefix="/api", tags=["people"], dependencies=[Depends(csrf_guard)])
hr_only = require_roles("hr")


def _as_datetime(d: date | None) -> datetime | None:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) if d else None


def _ensure_unique(db, employee_id: str | None, email: str | None, phone: str | None, exclude_id: str | None = None) -> None:
    """Clear message before inserting; the unique indexes still guard against races."""
    for field, value, label in (("employee_id", employee_id, "employee ID"), ("email", email, "email"), ("phone", phone, "phone number")):
        if value and db.users.find_one({field: value, "_id": {"$ne": exclude_id}}, {"_id": 1}):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Another employee already has this {label}.")


def _names(db) -> dict[str, str]:
    return {u["_id"]: u["name"] for u in db.users.find({}, {"name": 1})}


def _check_links(db, role: str, team_lead_id: str | None, manager_id: str | None, self_id: str | None = None) -> tuple[str | None, str | None]:
    """Validate who someone reports to. Returns the (team_lead_id, manager_id) to store."""
    if role in ("hr", "manager"):
        return None, None
    if role == "team_lead":
        team_lead_id = None
    if team_lead_id:
        tl = db.users.find_one({"_id": team_lead_id, "role": "team_lead", "active": True})
        if not tl or team_lead_id == self_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose an active Team Lead.")
        manager_id = manager_id or tl.get("manager_id")  # default to the Team Lead's manager
    if manager_id:
        if not db.users.find_one({"_id": manager_id, "role": "manager", "active": True}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose an active Manager.")
    return team_lead_id, manager_id


@router.get("/users", dependencies=[Depends(hr_only)])
def list_users(q: str | None = Query(default=None, max_length=80), role: str | None = None, active: bool | None = None) -> dict:
    db = get_db()
    filt: dict = {}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        filt["$or"] = [{"name": rx}, {"employee_id": rx}, {"email": rx}, {"phone": rx}, {"department": rx}]
    if role in ROLE_LABELS:
        filt["role"] = role
    if active is not None:
        filt["active"] = active
    names = _names(db)
    items = [public_user(u, names, full=True) for u in db.users.find(filt).sort("employee_id", 1)]
    return {"items": items, "total": len(items)}


@router.get("/users/options", dependencies=[Depends(hr_only)])
def user_options() -> dict:
    """Choices for the 'reports to' fields on the HR form."""
    db = get_db()
    def pick(role):
        return [{"id": u["_id"], "name": u["name"], "employee_id": u["employee_id"], "manager_id": u.get("manager_id")}
                for u in db.users.find({"role": role, "active": True}).sort("name", 1)]
    depts = sorted({d for d in db.users.distinct("department") if d})
    return {"team_leads": pick("team_lead"), "managers": pick("manager"), "departments": depts,
            "roles": [{"value": k, "label": v} for k, v in ROLE_LABELS.items()]}


@router.post("/users", status_code=201)
def create_user(body: UserCreateIn, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    tl_id, mgr_id = _check_links(db, body.role, body.team_lead_id, body.manager_id)
    temp = temporary_password()
    now = datetime.now(timezone.utc)
    doc = {
        "_id": uuid.uuid4().hex, "employee_id": body.employee_id, "name": body.name.strip(),
        "email": body.email.lower(), "role": body.role, "department": body.department.strip(),
        "designation": body.designation.strip(), "team_lead_id": tl_id, "manager_id": mgr_id,
        "joined_on": _as_datetime(body.joined_on), "active": True, "password_hash": hash_password(temp),
        "must_change_password": True, "token_version": 0, "failed_logins": 0, "locked_until": None,
        "created_at": now, "updated_at": now, "last_login_at": None, "created_by": actor["_id"],
    }
    if phone := normalize_phone(body.phone):
        doc["phone"] = phone
    _ensure_unique(db, doc["employee_id"], doc["email"], doc.get("phone"))
    try:
        db.users.insert_one(doc)
    except DuplicateKeyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, duplicate_message(e))
    audit.record("user_created", request, actor=actor, target=doc, detail=ROLE_LABELS[body.role])
    # The temporary password is returned once so HR can hand it over; it is never stored in plain text.
    return {"user": public_user(doc, _names(db), full=True), "temporary_password": temp}


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdateIn, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    data = body.model_dump(exclude_unset=True)
    new_role = data.get("role", user["role"])

    if new_role != user["role"]:
        if user["role"] == "hr" and db.users.count_documents({"role": "hr", "active": True}) <= 1:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "There must be at least one active HR account.")
        if user["role"] == "team_lead" and (n := db.users.count_documents({"team_lead_id": user_id, "active": True})):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Move this Team Lead's {n} team members to another Team Lead first.")
        if user["role"] == "manager" and (n := db.users.count_documents({"manager_id": user_id, "active": True})):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Move the {n} people who report to this Manager first.")

    tl_id, mgr_id = _check_links(db, new_role, data.get("team_lead_id", user.get("team_lead_id")),
                                 data.get("manager_id", user.get("manager_id")), self_id=user_id)
    update: dict = {"team_lead_id": tl_id, "manager_id": mgr_id, "role": new_role, "updated_at": datetime.now(timezone.utc)}
    for key in ("name", "department", "designation"):
        if data.get(key):
            update[key] = data[key].strip()
    if data.get("email"):
        update["email"] = str(data["email"]).lower()
    if "joined_on" in data:
        update["joined_on"] = _as_datetime(data["joined_on"])
    unset = {}
    if "phone" in data:
        if phone := normalize_phone(data["phone"]):
            update["phone"] = phone
        else:
            unset["phone"] = ""
    _ensure_unique(db, None, update.get("email"), update.get("phone"), exclude_id=user_id)
    if new_role != user["role"]:
        update["token_version"] = user.get("token_version", 0) + 1  # new role takes effect at next sign-in
    try:
        db.users.update_one({"_id": user_id}, {"$set": update, **({"$unset": unset} if unset else {})})
    except DuplicateKeyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, duplicate_message(e))
    user = db.users.find_one({"_id": user_id})
    audit.record("user_updated", request, actor=actor, target=user)
    return public_user(user, _names(db), full=True)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: str, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    temp = temporary_password()
    db.users.update_one({"_id": user_id}, {"$set": {
        "password_hash": hash_password(temp), "must_change_password": True, "failed_logins": 0, "locked_until": None,
        "token_version": user.get("token_version", 0) + 1, "updated_at": datetime.now(timezone.utc)}})
    from .. import sessions
    sessions.revoke_all(user_id)
    audit.record("password_reset", request, actor=actor, target=user)
    return {"temporary_password": temp}


@router.post("/users/{user_id}/reset-2fa")
def reset_2fa(user_id: str, request: Request, actor: dict = Depends(hr_only)) -> dict:
    """For a lost phone: turns two-step sign-in off and signs the person out everywhere. They set it up again."""
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if user_id == actor["_id"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Another HR person has to reset your own two-step sign-in.")
    from .. import sessions
    db.users.update_one({"_id": user_id}, {"$unset": {"twofa": "", "twofa_pending": ""}, "$inc": {"token_version": 1}})
    sessions.revoke_all(user_id)
    audit.record("twofa_reset", request, actor=actor, target=user)
    return {"ok": True}


@router.post("/users/{user_id}/sign-out-everywhere")
def sign_out_everywhere(user_id: str, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    from .. import sessions
    db.users.update_one({"_id": user_id}, {"$inc": {"token_version": 1}})
    n = sessions.revoke_all(user_id)
    audit.record("signed_out_everywhere", request, actor=actor, target=user, detail=f"{n} session(s)")
    return {"ended": n}


@router.post("/users/{user_id}/status")
def set_status(user_id: str, body: StatusIn, request: Request, actor: dict = Depends(hr_only)) -> dict:
    db = get_db()
    user = db.users.find_one({"_id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if not body.active:
        if user_id == actor["_id"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You can't deactivate your own account.")
        if user["role"] == "team_lead" and (n := db.users.count_documents({"team_lead_id": user_id, "active": True})):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Move this Team Lead's {n} team members to another Team Lead first.")
        if user["role"] == "manager" and (n := db.users.count_documents({"manager_id": user_id, "active": True})):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Move the {n} people who report to this Manager first.")
    update = {"active": body.active, "updated_at": datetime.now(timezone.utc)}
    if not body.active:
        update["token_version"] = user.get("token_version", 0) + 1  # signs them out everywhere
        from .. import sessions
        sessions.revoke_all(user_id)
    db.users.update_one({"_id": user_id}, {"$set": update})
    audit.record("user_activated" if body.active else "user_deactivated", request, actor=actor, target=user)
    return public_user(db.users.find_one({"_id": user_id}), _names(db), full=True)


def scope_filter(user: dict) -> dict:
    """Which colleagues each role may see in the directory."""
    db = get_db()
    me = user["_id"]
    if user["role"] == "hr":
        return {}
    if user["role"] == "manager":
        tl_ids = [u["_id"] for u in db.users.find({"manager_id": me, "role": "team_lead"}, {"_id": 1})]
        return {"$or": [{"_id": me}, {"manager_id": me}, {"team_lead_id": {"$in": tl_ids}}]}
    if user["role"] == "team_lead":
        ids = [i for i in [me, user.get("manager_id")] if i]
        return {"$or": [{"_id": {"$in": ids}}, {"team_lead_id": me}]}
    ids = [i for i in [me, user.get("team_lead_id"), user.get("manager_id")] if i]
    ors: list[dict] = [{"_id": {"$in": ids}}]
    if user.get("team_lead_id"):
        ors.append({"team_lead_id": user["team_lead_id"]})
    return {"$or": ors}


@router.get("/people")
def people(q: str | None = Query(default=None, max_length=80), user: dict = Depends(ready_user)) -> dict:
    db = get_db()
    filt = scope_filter(user)
    filt = {"$and": [filt, {"active": True}]} if filt else {"active": True}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        filt = {"$and": [filt, {"$or": [{"name": rx}, {"employee_id": rx}, {"department": rx}, {"designation": rx}]}]}
    names = _names(db)
    items = [public_user(u, names) for u in db.users.find(filt).sort("name", 1)]
    return {"items": items, "total": len(items)}


@router.get("/audit", dependencies=[Depends(hr_only)])
def audit_log(limit: int = Query(default=100, ge=1, le=500)) -> dict:
    return {"items": audit.recent(limit)}
