"""Phase 12: what Slack and Teams share — turning chat messages into tasks (the same LangGraph pipeline as
email), answering with the assistant, button actions, the daily digest, and per-person channel choices."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException

from . import ai, pipeline
from .config import get_settings
from .db import get_db

log = logging.getLogger(__name__)

SOURCE_LABEL = {"slack": "Slack", "teams": "Microsoft Teams"}


def wants(user: dict, channel: str) -> bool:
    """Each person can turn Slack or Teams messages off for themselves (on by default)."""
    return (user.get("chat_prefs") or {}).get(channel, True)


# ---------------------------------------------------------------- messages -> tasks

def ingest(source: str, msg_id: str, reader: dict, *, text: str, from_name: str, from_email: str = "", where: str = "",
           link: str | None = None, sent_at: datetime | None = None) -> int:
    """Run one chat message through the pipeline for one reader. Each (message, reader) is read once."""
    db = get_db()
    key = f"{source}:{msg_id}:{reader['_id']}"
    if db.chat_messages.find_one({"_id": key}, {"_id": 1}):
        return 0
    message = {"source": source, "subject": f"{SOURCE_LABEL[source]} message{(' in ' + where) if where else ''}", "body": text[:6000],
               "from_name": from_name, "from_email": from_email, "to": reader["email"], "cc": "",
               "received_at": sent_at or datetime.now(timezone.utc)}
    doc = {"_id": key, "source": source, "user_id": reader["_id"], "at": datetime.now(timezone.utc), "where": where, "tasks": 0}
    try:
        res = pipeline.analyse(message, reader)
    except ai.AIError as e:
        log.warning("%s message %s not analysed: %s", source, msg_id, e)
        return 0  # not recorded, so a later copy of the message can try again
    from .mailsync import new_task
    created = 0
    for t in res["tasks"]:
        task = new_task(reader["_id"], t, source=source)
        task.update(chat_source=SOURCE_LABEL[source], chat_from=from_name, chat_where=where, chat_link=link)
        db.tasks.insert_one(task)
        created += 1
        from . import calsync
        calsync.push_task_if_enabled(reader["_id"], task)
    doc["tasks"] = created
    db.chat_messages.insert_one(doc)
    if created:
        from . import notify
        notify.send(reader["_id"], "chat_task", f"{created} task{'s' if created > 1 else ''} from {from_name} on {SOURCE_LABEL[source]}",
                    (res.get("summary") or "")[:300] or None, "/tasks", channels=False)
    return created


# ---------------------------------------------------------------- the assistant from chat

def assistant_answer(user: dict, text: str) -> tuple[str, list[dict]]:
    """Same assistant, tools and permissions as in the app. Proposals still need a confirm."""
    from .routers.assistant import ChatIn, chat
    try:
        out = chat(ChatIn(messages=[{"role": "user", "text": text[:4000]}]), user)
    except HTTPException as e:
        return str(e.detail), []
    return out["reply"], out["actions"]


def act(user: dict, action: str) -> str:
    """A button pressed in Slack, run as that person with the app's own checks."""
    kind, _, ref = action.partition(":")
    try:
        if kind == "cos_confirm":
            from .routers.assistant import ConfirmIn, confirm
            r = confirm(ref, ConfirmIn(), None, user)
            if r.get("needs_confirm"):
                return f"{r['message']} Open CommitmentOS to go ahead anyway."
            return r.get("message") if r.get("done") else (r.get("error") or "That couldn't be done.")
        if kind == "cos_cancel":
            from .routers.assistant import cancel
            cancel(ref, user)
            return "Cancelled."
        if kind in ("cos_leave_approve", "cos_leave_decline"):
            from .routers.leave import DecideIn, decide
            r = decide(ref, DecideIn(approve=kind == "cos_leave_approve"), None, user)
            return f"{'Approved' if kind == 'cos_leave_approve' else 'Declined'}: {r['name']}, {r['type_label'].lower()} {r['start_date']} to {r['end_date']}."
        if kind == "cos_ts_approve":
            from .routers.timesheets import DecideIn as TsDecide, decide as ts_decide
            r = ts_decide(ref, TsDecide(approve=True), None, user)
            return f"Approved: {r['name']}'s timesheet for the week of {r['week']}."
        if kind in ("cos_handover_ok", "cos_handover_keep"):
            from .routers.planning import HandoverDecideIn, decide_handover
            r = decide_handover(ref, HandoverDecideIn(approve=kind == "cos_handover_ok"), None, user)["handover"]
            return r.get("decided_note") or (f"Handed to {r['to_name']}." if r["status"] == "approved" else "Kept with them.")
    except HTTPException as e:
        return str(e.detail)
    return "That button is no longer valid."


# ---------------------------------------------------------------- daily digest (counts and names, never private titles)

def digest(today: date | None = None) -> tuple[str, list[str]]:
    from . import planning
    db = get_db()
    d = today or date.fromisoformat(planning.today_str())
    ds = d.isoformat()
    names = {u["_id"]: u["name"] for u in db.users.find({"active": True}, {"name": 1})}
    away = sorted(names[lv["user_id"]] for lv in db.leaves.find({"status": "approved", "start_date": {"$lte": ds}, "end_date": {"$gte": ds}})
                  if lv["user_id"] in names)
    hol = list(db.holidays.find({"date": {"$gte": ds, "$lte": (d + timedelta(days=7)).isoformat()}}).sort("date", 1))
    open_q = {"status": {"$in": ["open", "in_progress", "blocked"]}, "user_id": {"$in": list(names)}}
    total = db.tasks.count_documents(open_q)
    overdue = db.tasks.count_documents({**open_q, "due_date": {"$lt": ds}})
    due_today = db.tasks.count_documents({**open_q, "due_date": ds})
    blocked = db.tasks.count_documents({**open_q, "status": "blocked"})
    lines = [f"*Open work:* {total} tasks · {due_today} due today · {overdue} overdue · {blocked} blocked"]
    users = [u for u in db.users.find({"active": True})]
    if users:
        st = planning.team_state(users, d, d + timedelta(days=6))
        over = sorted(s["user"]["name"] for s in st.values() if s["load"] > 1)
        if over:
            lines.append(f"*Overbooked this week:* {', '.join(over)}")
    lines.append(f"*Away today:* {', '.join(away)}" if away else "*Away today:* no one")
    if hol:
        lines.append("*Holidays this week:* " + ", ".join(f"{h['name']} ({datetime.fromisoformat(h['date']).strftime('%a %d %b')})" for h in hol))
    risky = []
    from .routers.projects import health
    for p in db.projects.find({"status": {"$in": ["planning", "active"]}}):
        tasks = list(db.tasks.find({"project_id": p["_id"]}, {"status": 1, "due_date": 1, "user_id": 1}))
        jira = list(db.jira_issues.find({"project": p.get("jira_project_key")}, {"category": 1, "due_date": 1})) if p.get("jira_project_key") else []
        hh = health(p, tasks, list(db.milestones.find({"project_id": p["_id"]})), jira)
        if hh["level"] != "green":
            first = next((f["text"] for f in hh["flags"] if f["level"] != "info"), "")
            risky.append(f"{p['name']} ({'at risk' if hh['level'] == 'red' else 'needs attention'}{': ' + first if first else ''})")
    if risky:
        lines.append("*Projects to look at:* " + "; ".join(risky))
    title = f"CommitmentOS daily digest · {d.strftime('%A %d %B')}"
    return title, lines


def digest_due(channel: str, now_local: datetime) -> bool:
    """Once a day per channel, at or after the configured time."""
    s = get_settings()
    h, m = (int(x) for x in s.slack_digest_time.split(":"))
    if (now_local.hour, now_local.minute) < (h, m) or now_local.weekday() >= 5:
        return False
    key = f"{channel}:{now_local.date().isoformat()}"
    db = get_db()
    if db.chat_digests.find_one({"_id": key}):
        return False
    db.chat_digests.insert_one({"_id": key, "at": datetime.now(timezone.utc)})
    return True


class DigestLoop:
    """Posts the daily digest to Slack and Teams once a weekday at SLACK_DIGEST_TIME (local time)."""

    def __init__(self) -> None:
        import threading
        self._stop = threading.Event()
        self._t = threading.Thread(target=self.run, daemon=True, name="chat-digest")

    def start(self) -> None:
        self._t.start()

    def stop(self) -> None:
        self._stop.set()

    def run_once(self, now_local: datetime | None = None) -> dict:
        from zoneinfo import ZoneInfo
        from . import slack, teams
        s = get_settings()
        now_local = now_local or datetime.now(ZoneInfo(s.timezone))
        out = {"slack": False, "teams": False}
        if s.slack_configured and s.slack_digest_channel and digest_due("slack", now_local):
            try:
                out["slack"] = slack.post_digest()
            except Exception as e:  # noqa: BLE001
                slack.status["last_error"] = str(e)[:300]
        if s.teams_workflow_url and digest_due("teams", now_local):
            try:
                out["teams"] = teams.post_digest()
            except Exception as e:  # noqa: BLE001
                teams.status["last_error"] = str(e)[:300]
        return out

    def run(self) -> None:
        while not self._stop.wait(60):
            try:
                self.run_once()
            except Exception:  # noqa: BLE001
                log.exception("digest failed")
