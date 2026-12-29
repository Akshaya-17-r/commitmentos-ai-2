"""Phase 15: reports and analytics. Weekly trends of the paper's measures and of everyday work, for the people
the viewer can see (employee: themself; lead and manager: their team; HR: everyone), with Excel and PDF export.

Load over time comes from a daily snapshot (one per person per day), so the trend starts on the day this
phase is installed; everything else is computed from existing records and covers the whole history.
"""
from __future__ import annotations

import io
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Literal

from .. import planning
from ..db import get_db
from ..deps import csrf_guard, ready_user
from .leave import managed_ids

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(csrf_guard)])
SOURCE = {"gmail": "Email", "outlook": "Outlook", "jira": "Jira", "assigned": "Assigned", "project": "Project", "manual": "Own", "automation": "n8n",
          "slack": "Slack", "teams": "Teams", "meeting": "Meeting"}


def scope(user: dict, user_id: str | None = None) -> list[dict]:
    db = get_db()
    ids = {user["_id"]} if user["role"] == "employee" else ({user["_id"]} | managed_ids(user))
    if user_id:
        if user_id not in ids:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
        ids = {user_id}
    return list(db.users.find({"_id": {"$in": list(ids)}}).sort("name", 1))


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _local_date(dt: datetime) -> date:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(planning.tz()).date()


# ---------------------------------------------------------------- daily load snapshot

def snapshot_loads(day: date | None = None) -> int:
    """Store today's Load for every active person once (the followup loop calls this). Hours only."""
    db = get_db()
    d = day or date.fromisoformat(planning.today_str())
    if db.load_snapshots.find_one({"date": d.isoformat()}, {"_id": 1}):
        return 0
    users = list(db.users.find({"active": True}))
    if not users:
        return 0
    st = planning.team_state(users, d, d + timedelta(days=6))
    docs = [{"_id": f"{uid}:{d.isoformat()}", "user_id": uid, "date": d.isoformat(), "load": s["load"] if s["load"] != float("inf") else 9.99,
             "open_h": s["open_h"], "cap_h": s["cap"], "meeting_h": s["meeting_h"]} for uid, s in st.items()]
    from pymongo.errors import BulkWriteError
    try:
        db.load_snapshots.insert_many(docs, ordered=False)
    except BulkWriteError as e:  # another request saved today's snapshot at the same moment
        if any(err.get("code") != 11000 for err in e.details.get("writeErrors", [])):
            raise
        return e.details.get("nInserted", 0)
    return len(docs)


# ---------------------------------------------------------------- the report

def build(user: dict, weeks: int = 12, user_id: str | None = None) -> dict:
    db = get_db()
    people = scope(user, user_id)
    ids = [p["_id"] for p in people]
    today = date.fromisoformat(planning.today_str())
    start = _monday(today) - timedelta(weeks=weeks - 1)
    week_keys = [(start + timedelta(weeks=i)).isoformat() for i in range(weeks)]
    W = {k: {"week": k, "created": 0, "done": 0, "on_time": 0, "late": 0, "lateness_days": 0, "hours": 0.0, "leave_days": 0.0,
             "load_avg": None, "overloaded": None} for k in week_keys}
    lo = datetime.combine(start, time(0), planning.tz()).astimezone(timezone.utc)

    def wk(d: date) -> str | None:
        k = _monday(d).isoformat()
        return k if k in W else None

    by_source: dict[str, int] = {}
    per: dict[str, dict] = {i: {"done": 0, "late": 0, "lateness": 0, "hours": 0.0, "leave_days": 0.0} for i in ids}
    for t in db.tasks.find({"user_id": {"$in": ids}, "$or": [{"created_at": {"$gte": lo}}, {"completed_at": {"$gte": lo}}]},
                           {"user_id": 1, "created_at": 1, "completed_at": 1, "status": 1, "due_date": 1, "source": 1}):
        if t.get("created_at") and (k := wk(_local_date(t["created_at"]))):
            W[k]["created"] += 1
            src = SOURCE.get(t.get("source") or "manual", t.get("source") or "Own")
            by_source[src] = by_source.get(src, 0) + 1
        if t.get("status") == "done" and t.get("completed_at") and (k := wk(fd := _local_date(t["completed_at"]))):
            W[k]["done"] += 1
            per[t["user_id"]]["done"] += 1
            if t.get("due_date"):
                late = (fd - date.fromisoformat(t["due_date"])).days
                if late > 0:
                    W[k]["late"] += 1
                    W[k]["lateness_days"] += late
                    per[t["user_id"]]["late"] += 1
                    per[t["user_id"]]["lateness"] += late
                else:
                    W[k]["on_time"] += 1
    for e in db.time_entries.find({"user_id": {"$in": ids}, "date": {"$gte": start.isoformat()}}, {"user_id": 1, "date": 1, "hours": 1}):
        if k := wk(date.fromisoformat(e["date"])):
            W[k]["hours"] += e["hours"]
            per[e["user_id"]]["hours"] += e["hours"]
    hol = planning._holidays(start, today)  # noqa: SLF001
    for lv in db.leaves.find({"user_id": {"$in": ids}, "status": "approved", "end_date": {"$gte": start.isoformat()}, "start_date": {"$lte": today.isoformat()}}):
        d = max(date.fromisoformat(lv["start_date"]), start)
        while d <= min(date.fromisoformat(lv["end_date"]), today):
            if d.weekday() < 5 and d.isoformat() not in hol and (k := wk(d)):
                amount = 0.5 if lv.get("half_day") else 1.0
                W[k]["leave_days"] += amount
                per[lv["user_id"]]["leave_days"] += amount
            d += timedelta(days=1)
    snaps: dict[str, list[float]] = {}
    for s in db.load_snapshots.find({"user_id": {"$in": ids}, "date": {"$gte": start.isoformat()}}, {"date": 1, "load": 1}):
        if k := wk(date.fromisoformat(s["date"])):
            snaps.setdefault(k, []).append(s["load"])
    for k, vals in snaps.items():
        W[k]["load_avg"] = round(sum(vals) / len(vals), 3)
        W[k]["overloaded"] = round(sum(1 for v in vals if v > 1) / len(vals), 3)
    series = []
    for k in week_keys:
        w = W[k]
        fin = w["on_time"] + w["late"]
        series.append({**w, "hours": round(w["hours"], 2), "miss_rate": round(w["late"] / fin, 4) if fin else None,
                       "mean_lateness": round(w["lateness_days"] / fin, 3) if fin else None})
    # totals over the window (Eq. 6 over everything finished with a due date)
    fin_all = sum(w["on_time"] + w["late"] for w in W.values())
    late_all = sum(w["late"] for w in W.values())
    st_now = planning.team_state(people, today, today + timedelta(days=6)) if people else {}
    rows = []
    for p in people:
        x = per[p["_id"]]
        s = st_now.get(p["_id"])
        rows.append({"id": p["_id"], "name": p["name"], "designation": p.get("designation"), "done": x["done"], "late": x["late"],
                     "miss_rate": round(x["late"] / x["done"], 4) if x["done"] else None, "hours": round(x["hours"], 2), "leave_days": x["leave_days"],
                     "load_now": None if not s or s["load"] == float("inf") else round(s["load"], 2),
                     "open_now": db.tasks.count_documents({"user_id": p["_id"], "status": {"$in": ["open", "in_progress", "blocked"]}}),
                     "overdue_now": db.tasks.count_documents({"user_id": p["_id"], "status": {"$in": ["open", "in_progress", "blocked"]}, "due_date": {"$lt": today.isoformat()}})})
    sprints: dict[str, dict] = {}
    for i in db.jira_issues.find({"user_id": {"$in": ids}, "sprint": {"$ne": None}}, {"sprint": 1, "category": 1, "points": 1}):
        sp = sprints.setdefault(i["sprint"]["name"], {"name": i["sprint"]["name"], "state": i["sprint"].get("state"), "end": i["sprint"].get("end"),
                                                      "issues": 0, "done": 0, "points": 0.0, "points_done": 0.0})
        sp["issues"] += 1
        sp["points"] += i.get("points") or 0
        if i.get("category") == "done":
            sp["done"] += 1
            sp["points_done"] += i.get("points") or 0
    return {
        "scope": {"who": "you" if len(people) == 1 and people[0]["_id"] == user["_id"] else f"{len(people)} people", "people": len(people),
                  "from": start.isoformat(), "to": today.isoformat(), "weeks": weeks},
        "totals": {"created": sum(w["created"] for w in W.values()), "done": sum(w["done"] for w in W.values()), "finished_with_due": fin_all,
                   "miss_rate": round(late_all / fin_all, 4) if fin_all else None,
                   "mean_lateness": round(sum(w["lateness_days"] for w in W.values()) / fin_all, 3) if fin_all else None,
                   "hours": round(sum(w["hours"] for w in W.values()), 2), "leave_days": sum(w["leave_days"] for w in W.values()),
                   "load_cv_now": (round(cv, 3) if (cv := planning.coeff_variation([s["load"] for s in st_now.values()])) is not None else None)},
        "series": series, "by_source": dict(sorted(by_source.items(), key=lambda x: -x[1])), "people": rows,
        "sprints": sorted(sprints.values(), key=lambda s: (s["state"] != "active", s["end"] or ""), reverse=False)[:10],
        "load_tracking_since": (db.load_snapshots.find_one({}, sort=[("date", 1)]) or {}).get("date"),
    }


@router.get("")
def report(weeks: int = Query(default=12, ge=2, le=52), user_id: str | None = None, user: dict = Depends(ready_user)) -> dict:
    snapshot_loads()
    return build(user, weeks, user_id)


# ---------------------------------------------------------------- exports

def _pct(x: float | None) -> str:
    return "—" if x is None else f"{round(x * 100)}%"


@router.get("/export.xlsx")
def export_xlsx(weeks: int = Query(default=12, ge=2, le=52), user_id: str | None = None, user: dict = Depends(ready_user)) -> StreamingResponse:
    r = build(user, weeks, user_id)
    name = f"CommitmentOS report {r['scope']['from']} to {r['scope']['to']}.xlsx"
    return StreamingResponse(io.BytesIO(xlsx_bytes(r)), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


def xlsx_bytes(r: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="4338CA")

    def sheet(ws, title, header, rows, widths=None):
        ws.title = title
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for row in rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        for i, h in enumerate(header, 1):
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, max(12, len(h) + 2))

    t = r["totals"]
    s = r["scope"]
    sheet(wb.active, "Summary", ["Measure", "Value"], [
        ["People", s["people"]], ["From", s["from"]], ["To", s["to"]], ["Tasks created", t["created"]], ["Tasks finished", t["done"]],
        ["Finished with a due date", t["finished_with_due"]], ["Share finished late (Eq. 6)", t["miss_rate"]], ["Average days late", t["mean_lateness"]],
        ["Hours logged", t["hours"]], ["Leave days taken", t["leave_days"]], ["Spread of load now (CV)", t["load_cv_now"]]], {1: 30, 2: 16})
    for row in wb["Summary"].iter_rows(min_row=8, max_row=8):
        row[1].number_format = "0%"
    ws = wb.create_sheet()
    sheet(ws, "Weekly", ["Week of", "Created", "Finished", "On time", "Late", "Share late", "Avg days late", "Hours logged", "Leave days", "Avg load", "Share overbooked"],
          [[w["week"], w["created"], w["done"], w["on_time"], w["late"], w["miss_rate"], w["mean_lateness"], w["hours"], w["leave_days"], w["load_avg"], w["overloaded"]]
           for w in r["series"]])
    for col in ("F", "K"):
        for c in ws[col][1:]:
            c.number_format = "0%"
    n = len(r["series"]) + 1
    bc = BarChart()
    bc.title, bc.y_axis.title = "Created vs finished", "Tasks"
    bc.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=n), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=1, min_row=2, max_row=n))
    ws.add_chart(bc, "M2")
    lc = LineChart()
    lc.title, lc.y_axis.title = "Share finished late", "Share"
    lc.add_data(Reference(ws, min_col=6, max_col=6, min_row=1, max_row=n), titles_from_data=True)
    lc.set_categories(Reference(ws, min_col=1, min_row=2, max_row=n))
    ws.add_chart(lc, "M20")
    ws = wb.create_sheet()
    sheet(ws, "People", ["Name", "Designation", "Finished", "Late", "Share late", "Hours logged", "Leave days", "Load now", "Open now", "Overdue now"],
          [[p["name"], p["designation"], p["done"], p["late"], p["miss_rate"], p["hours"], p["leave_days"], p["load_now"], p["open_now"], p["overdue_now"]] for p in r["people"]],
          {1: 24, 2: 22})
    for c in ws["E"][1:]:
        c.number_format = "0%"
    if r["sprints"]:
        sheet(wb.create_sheet(), "Sprints", ["Sprint", "State", "Ends", "Issues", "Done", "Points", "Points done"],
              [[x["name"], x["state"], x["end"], x["issues"], x["done"], x["points"], x["points_done"]] for x in r["sprints"]], {1: 24})
    if r["by_source"]:
        sheet(wb.create_sheet(), "Sources", ["Where tasks came from", "Tasks"], [[k, v] for k, v in r["by_source"].items()], {1: 26})
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def pdf_bytes(r: dict, title: str) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.charts.linecharts import HorizontalLineChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    st = getSampleStyleSheet()
    ink, accent, soft = colors.HexColor("#1f2937"), colors.HexColor("#4338ca"), colors.HexColor("#c7d2fe")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=title)
    s, t = r["scope"], r["totals"]
    story = [Paragraph(title, st["Title"]), Paragraph(f"{s['people']} {'person' if s['people'] == 1 else 'people'} · {s['from']} to {s['to']}", st["Normal"]), Spacer(1, 6 * mm)]
    kp = [["Finished", "Share late", "Avg days late", "Hours logged", "Leave days"],
          [t["done"], _pct(t["miss_rate"]), "—" if t["mean_lateness"] is None else f"{t['mean_lateness']:.1f}", f"{t['hours']:g}", f"{t['leave_days']:g}"]]
    tb = Table(kp, colWidths=[34 * mm] * 5)
    tb.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, 0), 8), ("TEXTCOLOR", (0, 0), (-1, 0), colors.grey), ("FONTSIZE", (0, 1), (-1, 1), 16),
                            ("TEXTCOLOR", (0, 1), (-1, 1), ink), ("BOTTOMPADDING", (0, 1), (-1, 1), 8)]))
    story += [tb, Spacer(1, 6 * mm)]
    labels = [datetime.fromisoformat(w["week"]).strftime("%d %b") for w in r["series"]]
    d = Drawing(170 * mm, 62 * mm)
    d.add(String(0, 58 * mm, "Tasks created and finished per week", fontSize=10, fillColor=ink, fontName="Helvetica"))
    bc = VerticalBarChart()
    bc.x, bc.y, bc.width, bc.height = 10 * mm, 8 * mm, 155 * mm, 44 * mm
    bc.data = [[w["created"] for w in r["series"]], [w["done"] for w in r["series"]]]
    bc.categoryAxis.categoryNames = labels
    bc.categoryAxis.labels.fontSize = 6
    bc.valueAxis.labels.fontSize = 7
    bc.valueAxis.valueMin = 0
    top = max([1] + bc.data[0] + bc.data[1])
    bc.valueAxis.valueStep = max(1, -(-top // 5))  # whole tasks only
    bc.bars[0].fillColor, bc.bars[1].fillColor = soft, accent
    bc.bars[0].strokeColor = bc.bars[1].strokeColor = None
    d.add(bc)
    story += [d, Paragraph("Light: created · Dark: finished", st["Italic"]), Spacer(1, 4 * mm)]
    miss = [w["miss_rate"] for w in r["series"]]
    if any(m is not None for m in miss):
        d2 = Drawing(170 * mm, 52 * mm)
        d2.add(String(0, 48 * mm, "Share of finished tasks done after their due date (gaps: nothing finished that week)", fontSize=10, fillColor=ink, fontName="Helvetica"))
        lc = HorizontalLineChart()
        lc.x, lc.y, lc.width, lc.height = 10 * mm, 8 * mm, 155 * mm, 34 * mm
        lc.data = [[(m * 100 if m is not None else None) for m in miss]]
        lc.categoryAxis.categoryNames = labels
        lc.categoryAxis.labels.fontSize = 6
        lc.valueAxis.valueMin, lc.valueAxis.labels.fontSize = 0, 7
        lc.valueAxis.labelTextFormat = "%d%%"
        lc.lines[0].strokeColor, lc.lines[0].strokeWidth = accent, 1.5
        lc.joinedLines = 1
        lc.lines.symbol = None
        from reportlab.graphics.widgets.markers import makeMarker
        lc.lines[0].symbol = makeMarker("FilledCircle", size=3, fillColor=accent)
        d2.add(lc)
        story += [d2, Spacer(1, 4 * mm)]
    if r["people"]:
        rows = [["Person", "Finished", "Late", "Share late", "Hours", "Leave", "Load now", "Overdue"]] + [
            [p["name"], p["done"], p["late"], _pct(p["miss_rate"]), f"{p['hours']:g}", f"{p['leave_days']:g}", _pct(p["load_now"]), p["overdue_now"]] for p in r["people"]]
        pt = Table(rows, repeatRows=1, colWidths=[46 * mm] + [17.5 * mm] * 7)
        pt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), accent), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")])]))
        story += [Paragraph("People", st["Heading2"]), pt]
    if r["sprints"]:
        sp = [["Sprint", "State", "Ends", "Done / issues", "Points done"]] + [[x["name"], x["state"] or "", x["end"] or "", f"{x['done']} / {x['issues']}", f"{x['points_done']:g} / {x['points']:g}"] for x in r["sprints"]]
        stb = Table(sp, repeatRows=1)
        stb.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), accent), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white)]))
        story += [Spacer(1, 4 * mm), Paragraph("Jira sprints", st["Heading2"]), stb]
    story += [Spacer(1, 6 * mm), Paragraph("Share late = finished after the due date ÷ finished with a due date (paper Eq. 6). Load = (open work + meetings) ÷ capacity.", st["Italic"])]
    doc.build(story)
    return buf.getvalue()


@router.get("/export.pdf")
def export_pdf(weeks: int = Query(default=12, ge=2, le=52), user_id: str | None = None, user: dict = Depends(ready_user)) -> StreamingResponse:
    r = build(user, weeks, user_id)
    title = "CommitmentOS report"
    data = pdf_bytes(r, title)
    name = f"CommitmentOS report {r['scope']['from']} to {r['scope']['to']}.pdf"
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})



# ---------------------------------------------------------------- Phase 16: save to Google Drive, send to Notion

class ShareIn(BaseModel):
    weeks: int = Field(default=12, ge=2, le=52)
    user_id: str | None = None
    format: Literal["sheet", "xlsx", "pdf"] = "sheet"


@router.post("/drive")
def to_drive(body: ShareIn, user: dict = Depends(ready_user)) -> dict:
    from .. import calsync, google
    acct = get_db().gmail_accounts.find_one({"user_id": user["_id"]})
    if not acct:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Google on the Email page first.")
    if google.DRIVE_SCOPE not in (acct.get("scopes") or []):
        raise HTTPException(status.HTTP_409_CONFLICT, "Google Drive isn't allowed yet. On the Email page, disconnect Google and connect again, ticking Drive.")
    r = build(user, body.weeks, body.user_id)
    base = f"CommitmentOS report {r['scope']['from']} to {r['scope']['to']}"
    try:
        tok = calsync._token(acct)  # noqa: SLF001
        if body.format == "pdf":
            f = google.drive_upload(tok, base + ".pdf", pdf_bytes(r, "CommitmentOS report"), "application/pdf")
        else:
            xl = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            f = google.drive_upload(tok, base + ("" if body.format == "sheet" else ".xlsx"), xlsx_bytes(r), xl,
                                    convert_to="application/vnd.google-apps.spreadsheet" if body.format == "sheet" else None)
    except google.GoogleError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"name": f["name"], "url": f.get("webViewLink")}


@router.post("/notion")
def to_notion(body: ShareIn, user: dict = Depends(ready_user)) -> dict:
    from .. import notion
    if not notion.configured():
        raise HTTPException(status.HTTP_409_CONFLICT, "Notion isn't set up. Ask HR to add NOTION_TOKEN and NOTION_PARENT_PAGE_ID to backend/.env.")
    r = build(user, body.weeks, body.user_id)
    t, s = r["totals"], r["scope"]
    blocks = [notion.para(f"{s['people']} {'person' if s['people'] == 1 else 'people'} · {s['from']} to {s['to']} · made by {user['name']} in CommitmentOS"),
              notion.heading("Summary"),
              notion.bullet(f"Finished: {t['done']} (created {t['created']})"),
              notion.bullet(f"Finished late: {_pct(t['miss_rate'])} of {t['finished_with_due']} with a due date"),
              notion.bullet(f"Average days late: {'—' if t['mean_lateness'] is None else round(t['mean_lateness'], 1)}"),
              notion.bullet(f"Hours logged: {t['hours']:g} · Leave days: {t['leave_days']:g}"),
              notion.heading("Week by week"),
              notion.table(["Week of", "Created", "Finished", "Late", "Share late", "Hours"],
                           [[w["week"], w["created"], w["done"], w["late"], _pct(w["miss_rate"]), f"{w['hours']:g}"] for w in r["series"]])]
    if len(r["people"]) > 1:
        blocks += [notion.heading("People"),
                   notion.table(["Person", "Finished", "Late", "Share late", "Hours", "Leave", "Overdue now"],
                                [[p["name"], p["done"], p["late"], _pct(p["miss_rate"]), f"{p['hours']:g}", f"{p['leave_days']:g}", p["overdue_now"]] for p in r["people"]])]
    try:
        page = notion.create_page(f"CommitmentOS report {s['from']} to {s['to']}", blocks)
    except notion.NotionError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return {"url": page["url"]}
