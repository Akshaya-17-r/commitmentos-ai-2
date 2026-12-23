"""HR imports a holiday list or a leave sheet from Excel or CSV: preview, then add to the calendar."""
from __future__ import annotations

import base64
import binascii
import io
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import audit, calsync, sheetimport
from ..db import get_db
from ..deps import csrf_guard, require_roles
from ..models import iso

router = APIRouter(prefix="/api/imports", tags=["imports"], dependencies=[Depends(csrf_guard)])
hr_only = require_roles("hr")
MAX_BYTES = 2 * 1024 * 1024


class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=4, max_length=int(MAX_BYTES * 1.4))
    kind: Literal["auto", "holidays", "leave"] = "auto"


class ApplyIn(BaseModel):
    rows: list[int] = Field(default_factory=list, max_length=2000)  # indexes into the preview's rows


def _public(doc: dict, full: bool = True) -> dict:
    rows = doc.get("rows", [])
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("ready", "check", "problem", "exists", "added", "skipped")}
    out = {"id": doc["_id"], "filename": doc["filename"], "kind": doc["kind"], "status": doc["status"], "used_ai": doc.get("used_ai", False),
           "ai_error": doc.get("ai_error"), "notes": doc.get("notes", []), "sheets": doc.get("sheets", []), "counts": counts,
           "created_at": iso(doc.get("created_at")), "applied_at": iso(doc.get("applied_at")), "undone_at": iso(doc.get("undone_at")),
           "added": doc.get("added", 0), "by": doc.get("by_name")}
    if full:
        out["rows"] = [{**r, "index": i} for i, r in enumerate(rows)]
    return out


@router.post("", status_code=201)
def upload(body: UploadIn, request: Request, user: dict = Depends(hr_only)) -> dict:
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The file didn't upload correctly. Try again.") from e
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is larger than 2 MB.")
    try:
        res = sheetimport.analyse(body.filename, data, body.kind)
    except sheetimport.ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    doc = {"_id": uuid.uuid4().hex, "filename": body.filename[:200], "status": "preview", "by": user["_id"], "by_name": user["name"],
           "created_at": datetime.now(timezone.utc), **res}
    get_db().imports.insert_one(doc)
    return _public(doc)


@router.get("")
def history(user: dict = Depends(hr_only)) -> dict:
    return {"items": [_public(d, full=False) for d in get_db().imports.find({}, {"rows": 0}).sort("created_at", -1).limit(30)]}


@router.get("/template")
def template(kind: Literal["holidays", "leave"] = "holidays", user: dict = Depends(hr_only)) -> StreamingResponse:
    import openpyxl
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    ws = wb.active
    if kind == "holidays":
        ws.title = "Holidays"
        ws.append(["Date", "Holiday", "Optional"])
        ws.append(["26-01-2027", "Republic Day", ""])
        ws.append(["14-01-2027", "Pongal", ""])
        ws.append(["04-11-2027", "Diwali (restricted)", "Yes"])
        widths = [14, 30, 10]
    else:
        ws.title = "Leave"
        ws.append(["Employee ID", "From", "To", "Leave type", "Half day", "Reason"])
        ws.append(["E001", "12-01-2027", "14-01-2027", "CL", "", "Family function"])
        ws.append(["E002", "20-01-2027", "20-01-2027", "SL", "Yes", "Doctor visit"])
        widths = [14, 14, 14, 12, 10, 30]
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="commitmentos-{kind}-template.xlsx"'})


@router.get("/{import_id}")
def get_import(import_id: str, user: dict = Depends(hr_only)) -> dict:
    doc = get_db().imports.find_one({"_id": import_id})
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import not found.")
    return _public(doc)


@router.post("/{import_id}/apply")
def apply(import_id: str, body: ApplyIn, request: Request, user: dict = Depends(hr_only)) -> dict:
    db = get_db()
    doc = db.imports.find_one({"_id": import_id})
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import not found.")
    if doc["status"] != "preview":
        raise HTTPException(status.HTTP_409_CONFLICT, "This file was already added.")
    chosen = set(body.rows)
    if not chosen:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick at least one row to add.")
    # Re-check right before saving: someone may have added holidays or leave since the preview.
    rows = doc["rows"]
    if doc["kind"] == "holidays":
        fresh = sheetimport.check("holidays", [r for r in rows], [], datetime.now(timezone.utc).date())
    else:
        fresh = sheetimport.check("leave", [{**r, "employee": r.get("employee_id") or r.get("employee_text")} for r in rows], [], datetime.now(timezone.utc).date())
    for old, new in zip(rows, fresh):  # keep the date warnings from the first check
        if old["status"] in ("problem", "check") and new["status"] == "ready":
            new["status"], new["problems"] = old["status"], old["problems"]
    now = datetime.now(timezone.utc)
    added = 0
    names = {}
    for i, r in enumerate(fresh):
        if i not in chosen or r["status"] not in ("ready", "check"):  # "check" rows go in only when HR ticks them
            r["status"] = "skipped" if r["status"] in ("ready", "check") else r["status"]
            continue
        if doc["kind"] == "holidays":
            db.holidays.insert_one({"_id": uuid.uuid4().hex, "date": r["date"], "name": r["name"], "optional": r["optional"], "source": "import",
                                    "import_id": import_id, "created_by": user["_id"], "created_at": now})
        else:
            lv = {"_id": uuid.uuid4().hex, "user_id": r["user_id"], "type": r["type"], "start_date": r["start_date"], "end_date": r["end_date"],
                  "half_day": r["half_day"], "days": r["days"], "reason": r["reason"] or "Imported by HR", "status": "approved",
                  "approver_id": user["_id"], "decided_by": user["_id"], "decided_at": now, "note": f"Imported from {doc['filename']}",
                  "source": "import", "import_id": import_id, "created_at": now, "updated_at": now}
            db.leaves.insert_one(lv)
            calsync.push_leave(r["user_id"], lv)
            names[r["user_id"]] = r["name"]
        r["status"] = "added"
        added += 1
    db.imports.update_one({"_id": import_id}, {"$set": {"rows": fresh, "status": "applied", "applied_at": now, "added": added}})
    what = "holidays" if doc["kind"] == "holidays" else f"leave rows for {len(names)} people"
    audit.record("import_applied", request, actor=user, detail=f"{added} {what} from {doc['filename']}")
    return _public(db.imports.find_one({"_id": import_id}))


@router.post("/{import_id}/undo")
def undo(import_id: str, request: Request, user: dict = Depends(hr_only)) -> dict:
    db = get_db()
    doc = db.imports.find_one({"_id": import_id})
    if not doc or doc["status"] != "applied":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing to undo for this file.")
    if doc["kind"] == "holidays":
        n = db.holidays.delete_many({"import_id": import_id}).deleted_count
    else:
        n = 0
        for lv in db.leaves.find({"import_id": import_id}):
            calsync.remove_leave(lv["user_id"], lv)
            db.leaves.delete_one({"_id": lv["_id"]})
            n += 1
    db.imports.update_one({"_id": import_id}, {"$set": {"status": "undone", "undone_at": datetime.now(timezone.utc)}})
    audit.record("import_undone", request, actor=user, detail=f"Removed {n} records added from {doc['filename']}")
    return {"removed": n}
