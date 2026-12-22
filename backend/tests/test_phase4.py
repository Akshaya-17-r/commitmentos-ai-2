"""Phase 4: importing holidays and leave from Excel/CSV.

Gemini is NOT called: the AI step is either switched off (so the rule-based reader runs)
or replaced by a fake answer. MongoDB is mongomock.
"""
import base64
import io
from datetime import date, datetime

import openpyxl
import pytest

from app import ai, sheetimport
from app.db import get_db

from .conftest import post
from .test_phase1 import first_login

Y = date.today().year + 1


def xlsx(rows, title="Sheet1") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(c, name, data: bytes, kind="auto"):
    return post(c, "/api/imports", {"filename": name, "content_base64": base64.b64encode(data).decode(), "kind": kind})


@pytest.fixture()
def no_ai(monkeypatch):
    def off(*a, **k):
        raise ai.AIError("Gemini rejected the API key. Check GEMINI_API_KEY in backend/.env.")
    monkeypatch.setattr(sheetimport, "ai_read", off)


@pytest.fixture()
def hr(client, org):
    assert post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"}).status_code == 200
    return org


HOLIDAY_SHEET = [
    [f"ACME India — Holiday List {Y}"],
    [],
    ["S.No", "Occasion", "Date", "Day", "Type"],
    [1, "Pongal", datetime(Y, 1, 14), "Thursday", "Fixed"],
    [2, "Republic Day", f"26-01-{Y}", "Tuesday", ""],
    [3, "Holi", f"22 Mar {Y}", "", "RH"],
    [4, "Diwali", f"31 Oct - 1 Nov {Y}", "", ""],
    [5, "Bad row", "someday", "", ""],
    [],
    ["", "Total: 5", "", "", ""],
]


def test_holiday_list_rule_reader_preview_apply_undo(client, hr, no_ai):
    post(client, "/api/holidays", {"date": f"{Y}-01-26", "name": "Republic Day"})  # already there
    r = upload(client, "holidays.xlsx", xlsx(HOLIDAY_SHEET))
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["kind"] == "holidays" and not p["used_ai"] and "API key" in p["ai_error"]
    by = {(x["name"], x["date"]): x for x in p["rows"]}
    assert by[("Pongal", f"{Y}-01-14")]["status"] == "ready"
    assert by[("Republic Day", f"{Y}-01-26")]["status"] == "exists"
    assert by[("Holi", f"{Y}-03-22")]["optional"] is True
    assert by[("Diwali", f"{Y}-10-31")]["status"] == by[("Diwali", f"{Y}-11-01")]["status"] == "ready"
    assert by[("Bad row", None)]["status"] == "problem"
    assert not any(x["name"].startswith("Total") and x["status"] == "ready" for x in p["rows"])
    ready = [x["index"] for x in p["rows"] if x["status"] == "ready"]
    assert len(ready) == 4
    r = post(client, f"/api/imports/{p['id']}/apply", {"rows": ready}).json()
    assert r["status"] == "applied" and r["added"] == 4
    hol = client.get(f"/api/holidays?year={Y}").json()["items"]
    assert [h["name"] for h in hol] == ["Pongal", "Republic Day", "Holi", "Diwali", "Diwali"]
    assert post(client, f"/api/imports/{p['id']}/apply", {"rows": ready}).status_code == 409
    # the same file again: everything already there
    again = upload(client, "holidays.xlsx", xlsx(HOLIDAY_SHEET)).json()
    assert all(x["status"] != "ready" for x in again["rows"])
    assert post(client, f"/api/imports/{p['id']}/undo").json()["removed"] == 4
    assert [h["name"] for h in client.get(f"/api/holidays?year={Y}").json()["items"]] == ["Republic Day"]


def test_ai_reader_and_date_cross_check(client, hr, monkeypatch):
    def fake(tables, kind, year):
        assert tables[0]["rows"][0]["cells"]["Occasion"] == "Pongal"
        return {"kind": "holidays", "notes": ["Skipped the total row."], "holidays": [
            {"sheet": "Sheet1", "row": 4, "date": f"{Y}-01-14", "name": "Pongal", "optional": False},
            {"sheet": "Sheet1", "row": 5, "date": f"{Y}-01-27", "name": "Republic Day", "optional": False},  # wrong day
            {"sheet": "Sheet1", "row": 8, "date": f"{Y}-08-15", "name": "Independence Day", "optional": False},  # made up
            {"sheet": "Nope", "row": 99, "date": f"{Y}-05-01", "name": "Invented", "optional": False},  # row doesn't exist
        ], "leaves": []}
    monkeypatch.setattr(sheetimport, "ai_read", fake)
    p = upload(client, "h.xlsx", xlsx(HOLIDAY_SHEET)).json()
    assert p["used_ai"] and p["notes"] == ["Skipped the total row."]
    rows = {x["name"]: x for x in p["rows"]}
    assert rows["Pongal"]["status"] == "ready"
    assert rows["Republic Day"]["status"] == "check" and "Check the date" in rows["Republic Day"]["problems"][0]
    assert rows["Independence Day"]["status"] == "check"  # row 8 says "someday": no date to back it
    assert "Invented" not in rows
    # a "check" row is added only when HR ticks it
    idx = {x["name"]: x["index"] for x in p["rows"]}
    r = post(client, f"/api/imports/{p['id']}/apply", {"rows": [idx["Pongal"], idx["Republic Day"]]}).json()
    assert r["added"] == 2
    assert {h["name"] for h in client.get(f"/api/holidays?year={Y}").json()["items"]} == {"Pongal", "Republic Day"}


def test_leave_sheet_csv(client, hr, no_ai):
    ids, temps = hr
    # Monday-based dates in the coming year so weekends are predictable
    mon = date(Y, 2, 1)
    while mon.weekday():
        mon = mon.replace(day=mon.day + 1)
    d = lambda n: mon.replace(day=mon.day + n).strftime("%d/%m/%Y")  # noqa: E731
    csv_text = "\n".join([
        "Emp Code,Name,From Date,To Date,Leave Type,Half Day,Remarks",
        f"E001,Divya Dev,{d(0)},{d(2)},CL,,Family function",
        f"ravi@corp.example.com,Ravi,{d(3)},{d(3)},SL,Yes,Fever",
        f"Arjun Lead,,{d(7)},{d(8)},EL,,Trip",
        f"E777,Ghost,{d(0)},{d(0)},CL,,",
        f"E001,Divya Dev,{d(1)},{d(1)},SL,,Overlap",
        f"E002,Ravi,{d(5)},{d(6)},CL,,Weekend",
    ])
    p = upload(client, "leave.csv", csv_text.encode(), kind="leave").json()
    rows = p["rows"]
    assert [r["status"] for r in rows] == ["ready", "ready", "ready", "problem", "exists", "problem"]
    assert rows[0]["name"] == "Divya Dev" and rows[0]["days"] == 3 and rows[0]["type"] == "casual"
    assert rows[1]["half_day"] and rows[1]["days"] == 0.5 and rows[1]["type"] == "sick"
    assert rows[2]["employee_id"] == "T001" and rows[2]["type"] == "earned"
    assert "E777" in rows[3]["problems"][0]
    assert "weekends" in rows[5]["problems"][0]
    r = post(client, f"/api/imports/{p['id']}/apply", {"rows": [0, 1, 2, 3]}).json()
    assert r["added"] == 3
    # Divya sees it as approved leave
    post(client, "/api/auth/logout")
    first_login(client, "E001", temps["e1"], "Divya1234")
    mine = client.get("/api/leaves").json()["items"]
    assert mine[0]["status"] == "approved" and mine[0]["decided_by_name"] == "Asha HR" and "leave.csv" in mine[0]["note"]
    # Only HR can import
    assert upload(client, "leave.csv", csv_text.encode()).status_code == 403
    assert client.get("/api/imports").status_code == 403


def test_auto_detects_leave_and_bad_files(client, hr, no_ai):
    data = xlsx([["Employee ID", "From", "To", "Type"], ["E001", f"02-02-{Y}", f"02-02-{Y}", "WFH"]], title="Leave")
    p = upload(client, "x.xlsx", data).json()
    assert p["kind"] == "leave" and p["rows"][0]["type"] == "wfh"
    assert "xlsx" in upload(client, "old.xls", b"\xd0\xcf\x11\xe0").json()["detail"]
    assert upload(client, "e.csv", b"\n\n").json()["detail"] == "The file looks empty."
    r = client.get("/api/imports/template?kind=leave")
    assert r.status_code == 200 and openpyxl.load_workbook(io.BytesIO(r.content)).active["A1"].value == "Employee ID"
    hist = client.get("/api/imports").json()["items"]
    assert len(hist) == 1 and hist[0]["status"] == "preview"
    assert get_db().leaves.count_documents({}) == 0  # previews save nothing
