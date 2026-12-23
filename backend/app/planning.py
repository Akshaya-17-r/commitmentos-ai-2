"""Planning core from the CommitmentOS paper (Section III-IV). Plain, deterministic Python: no AI calls,
so every number can be checked and every suggestion explained.

  Eq. 1  commitment c = <owner, requester, source, due, effort h^, skill k, status, links>   -> commitment()
  Eq. 2  Cap_e(W)  = H*|W| - L_e(W)                                                          -> capacity()
  Eq. 3  Load_e(W) = (B_e + M_e(W)) / Cap_e(W)                                               -> load()
  Eq. 4  S(e,t)    = w1*K + w2*A + w3*C + w4*P                                               -> score()
  Eq. 5  P_e       = (on_time + 4) / (done + 5)                                              -> reliability()
  Eq. 6  Miss      = share of finished tasks completed after their due date                  -> miss_rate()
  Alg. 1 leave-aware handover                                                                -> handover_candidates()
  Sec. IV-E two-pass earliest-due-date planner with a daily cap                              -> schedule()
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import get_settings
from .db import get_db

OPEN = ("open", "in_progress", "blocked")
SOURCES = {"gmail": "e-mail", "outlook": "e-mail", "jira": "tracker", "assigned": "assigned", "project": "project", "manual": "own",
           "automation": "automation", "slack": "chat", "teams": "chat", "meeting": "meeting"}
WEIGHTS = {"tuned": (0.40, 0.10, 0.50, 0.00), "default": (0.40, 0.25, 0.25, 0.10)}
HANDOVER_EXTRA_H = 0.5
NEUTRAL_SKILL = 0.5  # K when a task names no skill, or the person has no rating for it


# ---------------------------------------------------------------- pure formulas

def capacity(hours_per_day: float, workdays: int, leave_hours: float) -> float:
    """Eq. 2."""
    return max(0.0, hours_per_day * workdays - leave_hours)


def load(open_hours: float, meeting_hours: float, cap: float) -> float:
    """Eq. 3. Above 1 means more is promised than the window holds."""
    need = open_hours + meeting_hours
    if cap <= 0:
        return math.inf if need > 0 else 0.0
    return need / cap


def availability(cap: float, meeting_hours: float, hours_per_day: float, workdays: int) -> float:
    """A_e: share of the window free of leave and meetings."""
    full = hours_per_day * workdays
    return 0.0 if full <= 0 else max(0.0, min(1.0, (cap - meeting_hours) / full))


def spare(ld: float) -> float:
    """C_e = 1 - min(Load, 1)."""
    return 1.0 - min(ld, 1.0)


def reliability(on_time: int, done: int) -> float:
    """Eq. 5: a newcomer starts at 0.8 and moves with evidence."""
    return (on_time + 4) / (done + 5)


def score(k: float, a: float, c: float, p: float, w: tuple[float, float, float, float]) -> float:
    """Eq. 4. Linear on purpose: the four terms are the explanation."""
    return w[0] * k + w[1] * a + w[2] * c + w[3] * p


def miss_rate(finished: list[tuple[str, str]]) -> float | None:
    """Eq. 6 over (due_date, finished_date) pairs."""
    return None if not finished else sum(1 for d, f in finished if f > d) / len(finished)


def mean_lateness(finished: list[tuple[str, str]]) -> float | None:
    if not finished:
        return None
    return sum(max(0, (date.fromisoformat(f) - date.fromisoformat(d)).days) for d, f in finished) / len(finished)


def coeff_variation(xs: list[float]) -> float | None:
    xs = [x for x in xs if math.isfinite(x)]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    if m == 0:
        return 0.0
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs)) / m


def handover_candidates(free_hours: float, items: list[dict], leave_end: date) -> list[dict]:
    """Algorithm 1, selection step. `items` are the person's open work sorted by due date, each with
    `hours` and `due` (date or None). An item is affected if it can't be finished in the hours left
    before the leave and falls due no later than two days after the person returns."""
    h, out = free_hours, []
    for c in items:
        h -= c["hours"]
        if h < 0 and c["due"] is not None and c["due"] <= leave_end + timedelta(days=2):
            out.append(c)
    return out


# ---------------------------------------------------------------- planner (Sec. IV-E)

@dataclass
class Interval:
    start: datetime
    end: datetime

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600


@dataclass
class PlanTask:
    id: str
    hours: float
    deadline: datetime | None
    title: str = ""


@dataclass
class Block:
    task_id: str
    start: datetime
    end: datetime


@dataclass
class PlanResult:
    blocks: list[Block]
    at_risk: list[str]
    unscheduled_hours: dict[str, float] = field(default_factory=dict)
    required_hours: float = 0.0
    available_hours: float = 0.0


def subtract(free: list[Interval], busy: list[Interval]) -> list[Interval]:
    busy = sorted(busy, key=lambda b: b.start)
    out: list[Interval] = []
    for f in sorted(free, key=lambda x: x.start):
        pieces = [f]
        for b in busy:
            nxt = []
            for p in pieces:
                if b.end <= p.start or b.start >= p.end:
                    nxt.append(p)
                    continue
                if b.start > p.start:
                    nxt.append(Interval(p.start, b.start))
                if b.end < p.end:
                    nxt.append(Interval(b.end, p.end))
            pieces = nxt
        out.extend(pieces)
    return [r for r in out if r.hours > 1e-9]


def schedule(tasks: list[PlanTask], free: list[Interval], *, now: datetime, daily_cap_h: float | None = None,
             tz: ZoneInfo | None = None, min_block_h: float = 0.5, max_block_h: float = 2.0) -> PlanResult:
    """Pass 1: earliest due date first; a task is placed only if all of it fits before its due date, so one
    impossible task can't push feasible ones out. Pass 2: what is left is placed anyway and flagged at risk.
    The daily cap stops a day from being filled past the person's stated capacity."""
    zone = tz or timezone.utc
    slots = sorted([Interval(max(f.start, now), f.end) for f in free if f.end > now], key=lambda i: i.start)
    slots = [s for s in slots if s.hours >= min_block_h - 1e-9]
    available = sum(s.hours for s in slots)
    used: dict[date, float] = {}
    blocks: list[Block] = []
    at_risk: list[str] = []
    unscheduled: dict[str, float] = {}

    def place(task: PlanTask, limit: datetime | None, dry: bool) -> tuple[float, list[Block]]:
        work = [Interval(s.start, s.end) for s in slots] if dry else slots
        u = dict(used) if dry else used
        remaining, placed, i = task.hours, [], 0
        while remaining > 1e-9 and i < len(work):
            s = work[i]
            day = s.start.astimezone(zone).date()
            cap_left = (math.inf if daily_cap_h is None else max(0.0, daily_cap_h - u.get(day, 0.0)))
            end_cap = min(s.end, limit) if limit else s.end
            fit = min((end_cap - s.start).total_seconds() / 3600, cap_left)
            if fit < min(min_block_h, remaining) - 1e-9:
                i += 1
                continue
            length = min(remaining, max_block_h, fit)
            end = s.start + timedelta(hours=length)
            placed.append(Block(task.id, s.start, end))
            u[day] = u.get(day, 0.0) + length
            remaining -= length
            work[i:i + 1] = [Interval(end, s.end)] if s.end - end > timedelta(seconds=1) else []
        return remaining, placed

    far = datetime.max.replace(tzinfo=timezone.utc)
    deferred = []
    for t in sorted(tasks, key=lambda t: (t.deadline or far, t.id)):
        if t.deadline and place(t, t.deadline, dry=True)[0] > 1e-9:
            deferred.append(t)
            continue
        left, placed = place(t, t.deadline, dry=False)
        blocks += placed
        if left > 1e-9:
            unscheduled[t.id] = round(left, 2)
            at_risk.append(t.id)
    for t in deferred:
        at_risk.append(t.id)
        left, placed = place(t, None, dry=False)
        blocks += placed
        if left > 1e-9:
            unscheduled[t.id] = round(left, 2)
    return PlanResult(sorted(blocks, key=lambda b: b.start), at_risk, unscheduled,
                      round(sum(t.hours for t in tasks), 2), round(available, 2))


# ---------------------------------------------------------------- reading real data

def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def hours_per_day() -> float:
    """H: contracted hours a day = working span minus lunch."""
    s = get_settings()
    span = (datetime.combine(date.today(), _hm(s.work_end)) - datetime.combine(date.today(), _hm(s.work_start))).total_seconds() / 3600
    return max(1.0, span - s.lunch_minutes / 60)


def task_hours(t: dict) -> float:
    """h^: the task's own estimate, else Jira story points, else a default by kind."""
    s = get_settings()
    if t.get("estimate_hours"):
        return float(t["estimate_hours"])
    if t.get("jira_points"):
        return float(t["jira_points"]) * s.hours_per_point
    return {"meeting": 1.0, "reply": 0.5, "review": 1.0}.get(t.get("kind") or "task", s.default_task_hours)


def remaining_hours(t: dict) -> float:
    """What's left of h^: estimate minus hours already logged (Phase 14); with no time logged, half of an
    in-progress task is assumed done. Something is always left while the task is open."""
    h = task_hours(t)
    logged = float(t.get("logged_hours") or 0)
    if logged > 0:
        return max(h - logged, min(0.5, h))
    return h * 0.5 if t.get("status") == "in_progress" else h


def commitment(t: dict) -> dict:
    """Eq. 1 view of any task, whatever tool it came from."""
    return {"id": t["_id"], "owner": t["user_id"], "requester": t.get("assigned_by_name") or t.get("asked_by"),
            "source": SOURCES.get(t.get("source") or "manual", t.get("source")), "due": t.get("due_date"),
            "effort_h": round(task_hours(t), 2), "skill": t.get("skill"), "status": t.get("status"),
            "links": {k: t[k] for k in ("jira_url", "email_id", "project_id") if t.get(k)}}


def workdays(start: date, end: date, holidays: set[str]) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


def _holidays(start: date, end: date) -> set[str]:
    return {h["date"] for h in get_db().holidays.find({"date": {"$gte": start.isoformat(), "$lte": end.isoformat()}, "optional": {"$ne": True}})}


def _leave_days(uids: list[str], start: date, end: date) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {u: set() for u in uids}
    for lv in get_db().leaves.find({"user_id": {"$in": uids}, "status": "approved", "start_date": {"$lte": end.isoformat()},
                                    "end_date": {"$gte": start.isoformat()}}):
        d = max(date.fromisoformat(lv["start_date"]), start)
        while d <= min(date.fromisoformat(lv["end_date"]), end):
            out[lv["user_id"]].add(d.isoformat())
            d += timedelta(days=1)
    return out


def _busy(uids: list[str], start: date, end: date) -> dict[str, list[Interval]]:
    """Timed busy blocks from Google Calendar and meetings booked here. Titles are never read."""
    db, zone = get_db(), tz()
    lo = datetime.combine(start, time(0), zone).astimezone(timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time(0), zone).astimezone(timezone.utc)
    out: dict[str, list[Interval]] = {u: [] for u in uids}
    seen: dict[str, set] = {u: set() for u in uids}
    for ev in db.calendar_events.find({"user_id": {"$in": uids}, "busy": True, "all_day": False, "start_utc": {"$lt": hi}, "end_utc": {"$gt": lo}},
                                      {"user_id": 1, "start_utc": 1, "end_utc": 1, "google_id": 1}):
        out[ev["user_id"]].append(Interval(_aware(ev["start_utc"]), _aware(ev["end_utc"])))
        seen[ev["user_id"]].add(ev.get("google_id"))
    for m in db.meetings.find({"status": "scheduled", "start_utc": {"$lt": hi}, "end_utc": {"$gt": lo}, "attendees.user_id": {"$in": uids}},
                              {"attendees": 1, "start_utc": 1, "end_utc": 1, "google_event_id": 1}):
        for a in m["attendees"]:
            u = a["user_id"]
            if u in out and a.get("response") != "no" and m.get("google_event_id") not in seen[u]:
                out[u].append(Interval(_aware(m["start_utc"]), _aware(m["end_utc"])))
    return out


def _aware(x: datetime) -> datetime:
    return x if x.tzinfo else x.replace(tzinfo=timezone.utc)


def _work_window(d: date) -> Interval:
    s, zone = get_settings(), tz()
    return Interval(datetime.combine(d, _hm(s.work_start), zone), datetime.combine(d, _hm(s.work_end), zone))


def _lunch(d: date) -> Interval | None:
    s, zone = get_settings(), tz()
    if s.lunch_minutes <= 0:
        return None
    st = datetime.combine(d, _hm(s.lunch_start), zone)
    return Interval(st, st + timedelta(minutes=s.lunch_minutes))


def _meeting_hours(busy: list[Interval], days: list[date]) -> float:
    """M_e(W): busy time inside working hours (outside it doesn't eat capacity), overlaps counted once."""
    total = 0.0
    for d in days:
        w = _work_window(d)
        parts = [Interval(max(b.start, w.start), min(b.end, w.end)) for b in busy if b.start < w.end and b.end > w.start]
        parts.sort(key=lambda i: i.start)
        cur = None
        for p in parts:
            if cur and p.start <= cur.end:
                cur.end = max(cur.end, p.end)
            else:
                if cur:
                    total += cur.hours
                cur = Interval(p.start, p.end)
        if cur:
            total += cur.hours
    return total


def _skill_of(user: dict, skill: str | None) -> float:
    if not skill:
        return NEUTRAL_SKILL
    return float((user.get("skills") or {}).get(skill.strip().lower(), 0.0))


def history(uids: list[str], days: int = 90) -> dict[str, dict]:
    """Finished tasks with a due date in the last `days`, per person: for P_e and the miss rate."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    out = {u: {"done": 0, "on_time": 0, "pairs": []} for u in uids}
    for t in get_db().tasks.find({"user_id": {"$in": uids}, "status": "done", "due_date": {"$ne": None}, "completed_at": {"$gte": since}},
                                 {"user_id": 1, "due_date": 1, "completed_at": 1}):
        f = _aware(t["completed_at"]).astimezone(tz()).date().isoformat()
        h = out[t["user_id"]]
        h["done"] += 1
        h["on_time"] += f <= t["due_date"]
        h["pairs"].append((t["due_date"], f))
    return out


def team_state(users: list[dict], start: date, end: date) -> dict[str, dict]:
    """Cap, Load, A, C, P for each person over the window [start, end] (Eq. 2-5)."""
    uids = [u["_id"] for u in users]
    H = hours_per_day()
    hol = _holidays(start, end)
    days = workdays(start, end, hol)
    leave = _leave_days(uids, start, end)
    busy = _busy(uids, start, end)
    hist = history(uids)
    open_h: dict[str, float] = {u: 0.0 for u in uids}
    for t in get_db().tasks.find({"user_id": {"$in": uids}, "status": {"$in": list(OPEN)}}):
        open_h[t["user_id"]] += remaining_hours(t)  # B_e: all open commitments, as in the paper
    out = {}
    for u in users:
        uid = u["_id"]
        leave_days = [d for d in days if d.isoformat() in leave[uid]]
        free_days = [d for d in days if d.isoformat() not in leave[uid]]
        L = H * len(leave_days)
        M = min(_meeting_hours(busy[uid], free_days), H * len(free_days))
        cap = capacity(H, len(days), L)
        ld = load(open_h[uid], M, cap)
        h = hist[uid]
        out[uid] = {"user": u, "H": H, "workdays": len(days), "leave_h": round(L, 2), "meeting_h": round(M, 2),
                    "open_h": round(open_h[uid], 2), "cap": round(cap, 2), "load": ld,
                    "A": availability(cap, M, H, len(days)), "C": spare(ld),
                    "P": reliability(h["on_time"], h["done"]), "done": h["done"], "on_time": h["on_time"],
                    "on_leave_days": [d.isoformat() for d in leave_days]}
    return out


def weights() -> tuple[float, float, float, float]:
    s = get_settings()
    if s.delegation_weights in WEIGHTS:
        return WEIGHTS[s.delegation_weights]
    try:
        w = tuple(float(x) for x in s.delegation_weights.split(","))
        if len(w) == 4 and all(x >= 0 for x in w) and sum(w) > 0:
            return w  # type: ignore[return-value]
    except ValueError:
        pass
    return WEIGHTS["tuned"]


def rank(candidates: list[dict], skill: str | None, due: date | None, exclude: set[str] = frozenset()) -> list[dict]:
    """Eq. 4 for every candidate, best first, each with its four terms so a manager can read why."""
    start = date.fromisoformat(today_str())
    end = max(due or start + timedelta(days=4), start)
    st = team_state([c for c in candidates if c["_id"] not in exclude], start, end)
    w = weights()
    rows = []
    for uid, s in st.items():
        k = _skill_of(s["user"], skill)
        total = score(k, s["A"], s["C"], s["P"], w)
        away_on_due = bool(due and due.isoformat() in s["on_leave_days"])
        rows.append({"id": uid, "name": s["user"]["name"], "designation": s["user"].get("designation"),
                     "score": round(total, 3), "K": round(k, 2), "A": round(s["A"], 2), "C": round(s["C"], 2), "P": round(s["P"], 2),
                     "load": _num(s["load"]), "open_h": s["open_h"], "meeting_h": s["meeting_h"], "cap_h": s["cap"],
                     "away_on_due": away_on_due, "why": _why(k, s, skill, away_on_due)})
    rows.sort(key=lambda r: (r["away_on_due"], -r["score"], r["name"]))
    return rows


def _num(x: float) -> float | None:
    return None if not math.isfinite(x) else round(x, 2)


def _why(k: float, s: dict, skill: str | None, away: bool) -> str:
    bits = []
    if skill:
        bits.append(f"{skill}: {'strong' if k >= 0.7 else 'some' if k >= 0.4 else 'little'} skill ({k:.2f})")
    ld = s["load"]
    bits.append("no free hours in the window" if not math.isfinite(ld) else f"{round(ld * 100)}% booked until the due date")
    if s["leave_h"]:
        bits.append(f"on leave {len(s['on_leave_days'])} day(s)")
    if away:
        bits.append("away on the due date")
    if s["done"]:
        bits.append(f"{s['on_time']}/{s['done']} recent tasks on time")
    return "; ".join(bits)


def today_str() -> str:
    return datetime.now(tz()).date().isoformat()


def free_intervals(user_id: str, start: date, end: date) -> list[Interval]:
    """Working time on working days, minus lunch, leave and busy calendar time."""
    hol = _holidays(start, end)
    leave = _leave_days([user_id], start, end)[user_id]
    free = []
    for d in workdays(start, end, hol):
        if d.isoformat() in leave:
            continue
        w = _work_window(d)
        lunch = _lunch(d)
        free += subtract([w], [lunch]) if lunch else [w]
    return subtract(free, _busy([user_id], start, end)[user_id])
