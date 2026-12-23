"""Request bodies, roles and how user records are shown to each role."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

Role = Literal["employee", "team_lead", "manager", "hr"]
ROLES: tuple[str, ...] = ("employee", "team_lead", "manager", "hr")
ROLE_LABELS = {"employee": "Employee", "team_lead": "Team Lead", "manager": "Manager", "hr": "HR"}


class LoginIn(BaseModel):
    identifier: str = Field(min_length=2, max_length=120, description="Employee ID, email or phone number")
    password: str = Field(min_length=1, max_length=200)


class SetupIn(BaseModel):
    employee_id: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=20)
    department: str = Field(default="Human Resources", max_length=60)
    designation: str = Field(default="HR Manager", max_length=60)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("employee_id")
    @classmethod
    def _emp(cls, v: str) -> str:
        return v.strip().upper()


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class UserCreateIn(BaseModel):
    employee_id: str = Field(min_length=2, max_length=20)
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=20)
    role: Role
    department: str = Field(min_length=1, max_length=60)
    designation: str = Field(min_length=1, max_length=60)
    team_lead_id: str | None = None
    manager_id: str | None = None
    joined_on: date | None = None

    @field_validator("employee_id")
    @classmethod
    def _emp(cls, v: str) -> str:
        return v.strip().upper()


class UserUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20)
    role: Role | None = None
    department: str | None = Field(default=None, min_length=1, max_length=60)
    designation: str | None = Field(default=None, min_length=1, max_length=60)
    team_lead_id: str | None = None
    manager_id: str | None = None
    joined_on: date | None = None


class StatusIn(BaseModel):
    active: bool


def iso(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def public_user(u: dict, names: dict[str, str] | None = None, full: bool = False) -> dict:
    """Shape a user document for the API. `full` adds account fields for HR and the user themself."""
    names = names or {}
    out = {
        "id": u["_id"],
        "employee_id": u["employee_id"],
        "name": u["name"],
        "email": u["email"],
        "phone": u.get("phone"),
        "role": u["role"],
        "role_label": ROLE_LABELS[u["role"]],
        "department": u.get("department"),
        "designation": u.get("designation"),
        "active": u.get("active", True),
        "team_lead_id": u.get("team_lead_id"),
        "team_lead_name": names.get(u.get("team_lead_id") or ""),
        "manager_id": u.get("manager_id"),
        "manager_name": names.get(u.get("manager_id") or ""),
        "joined_on": iso(u.get("joined_on")),
    }
    if full:
        out.update({
            "must_change_password": u.get("must_change_password", False),
            "twofa_enabled": bool((u.get("twofa") or {}).get("enabled")),
            "erased": bool(u.get("erased_at")),
            "last_login_at": iso(u.get("last_login_at")),
            "locked": bool(u.get("locked_until")) and u["locked_until"] > datetime.now(u["locked_until"].tzinfo),
            "created_at": iso(u.get("created_at")),
        })
    return out
