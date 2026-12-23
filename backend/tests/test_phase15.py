"""Phase 15: reports. Numbers are worked by hand; exports are opened and read back."""
import io
from datetime import date, datetime, time, timedelta, timezone

from openpyxl import load_workbook

from app import planning
from app.db import get_db
from app.routers.reports import snapshot_loads

from .conftest import H, post
from .test_phase10 import as_, people

T = date.today()
MON = T - timedelta(days=T.weekday())
LAST = MON - timedelta(days=7)


def _at(d: date, h: int = 12) -> datetime:
    return datetime.combine(d, time(h), planning.tz()).astimezone(timezone.utc)


def _seed(ids):
    db = get_db()
    rows = [  # (owner, created, finished, due) -> last week: 2 finished (1 late by 2 days), this week: 1 on time
        ("e1", LAST, LAST + timedelta(days=1), LAST + timedelta(days=3)),
        ("e1", LAST, LAST + timedelta(days=4), LAST + timedelta(days=2)),
        ("e2", MON, MON, MON),
        ("e2", MON, None, MON - timedelta(days=1)),  # open and overdue
    ]
    for i, (who, c, f, due) in enumerate(rows):
        db.tasks.insert_one({"_id": f"r{i}", "user_id": ids[who], "title": f"Task {i}", "status": "done" if f else "open", "source": "jira" if i == 0 else "manual",
                             "created_at": _at(c), "completed_at": _at(f) if f else None, "due_date": due.isoformat(), "updated_at": _at(c)})
    db.time_entries.insert_many([{"_id": "h1", "user_id": ids["e1"], "date": LAST.isoformat(), "hours": 6, "label": "x"},
                                 {"_id": "h2", "user_id": ids["e2"], "date": MON.isoformat(), "hours": 3, "label": "x"}])
    db.leaves.insert_one({"_id": "lv", "user_id": ids["e2"], "status": "approved", "start_date": (LAST + timedelta(days=3)).isoformat(),
                          "end_date": (LAST + timedelta(days=6)).isoformat(), "type": "casual", "days": 2})  # Thu-Sun = 2 working days


def test_report_numbers_and_scope(client, org):
    ids = people(client, org)
    _seed(ids)
    as_(client, "T001", "Arjun1234")
    r = client.get("/api/reports?weeks=4").json()
    by = {w["week"]: w for w in r["series"]}
    lw, tw = by[LAST.isoformat()], by[MON.isoformat()]
    assert (lw["created"], lw["done"], lw["on_time"], lw["late"], lw["miss_rate"], lw["mean_lateness"]) == (2, 2, 1, 1, 0.5, 1.0)
    assert (tw["created"], tw["done"], tw["miss_rate"]) == (2, 1, 0.0)
    assert lw["hours"] == 6 and tw["hours"] == 3 and lw["leave_days"] == 2
    assert r["totals"]["miss_rate"] == round(1 / 3, 4) and r["totals"]["done"] == 3 and r["by_source"]["Jira"] == 1
    ravi = next(p for p in r["people"] if p["name"] == "Ravi Dev")
    assert ravi["overdue_now"] == 1 and ravi["leave_days"] == 2
    assert tw["load_avg"] is not None  # today's snapshot was taken
    assert {p["name"] for p in r["people"]} == {"Arjun Lead", "Divya Dev", "Ravi Dev"}  # the lead's team, not the other department
    assert client.get(f"/api/reports?user_id={ids['other']}").status_code == 404
    one = client.get(f"/api/reports?weeks=4&user_id={ids['e1']}").json()
    assert one["totals"]["done"] == 2 and [p["name"] for p in one["people"]] == ["Divya Dev"]
    as_(client, "E001", "Divya1234")
    mine = client.get("/api/reports?weeks=4").json()
    assert [p["name"] for p in mine["people"]] == ["Divya Dev"] and mine["scope"]["who"] == "you"
    assert client.get(f"/api/reports?user_id={ids['e2']}").status_code == 404


def test_snapshot_once_a_day(client, org):
    people(client, org)
    assert snapshot_loads() > 0
    assert snapshot_loads() == 0  # already taken today
    assert get_db().load_snapshots.count_documents({"date": planning.today_str()}) == get_db().users.count_documents({"active": True})


def test_excel_and_pdf_exports(client, org):
    ids = people(client, org)
    _seed(ids)
    as_(client, "T001", "Arjun1234")
    x = client.get("/api/reports/export.xlsx?weeks=4")
    assert x.status_code == 200 and "attachment" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[:3] == ["Summary", "Weekly", "People"]
    summary = {r[0].value: r[1].value for r in wb["Summary"].iter_rows(min_row=2)}
    assert summary["Tasks finished"] == 3 and abs(summary["Share finished late (Eq. 6)"] - 1 / 3) < 1e-3
    assert len(wb["Weekly"]._charts) == 2 and wb["Weekly"].max_row == 5  # header + 4 weeks
    names = [r[0].value for r in wb["People"].iter_rows(min_row=2)]
    assert "Outside Person" not in names and "Divya Dev" in names
    p = client.get("/api/reports/export.pdf?weeks=4")
    assert p.status_code == 200 and p.content[:5] == b"%PDF-" and len(p.content) > 3000
    from pypdf import PdfReader
    text = "".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)
    assert "CommitmentOS report" in text and "Divya Dev" in text and "33%" in text
