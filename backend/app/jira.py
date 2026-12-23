"""Read-only Jira Cloud sync.

Uses one API token from backend/.env. Issues come from the enhanced search endpoint
(POST /rest/api/3/search/jql, paged with nextPageToken). Each issue's assignee is matched to
an employee by email, then by exact name; HR can set or fix a match by hand. Matched issues
become read-only tasks for that person. Nothing is ever written back to Jira.
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone

import httpx

from .config import get_settings
from .db import get_db

log = logging.getLogger("commitmentos.jira")
transport: httpx.BaseTransport | None = None  # tests replace this
MAX_PAGES = 20
_lock = threading.Lock()


class JiraError(Exception):
    """A problem talking to Jira, safe to show."""


def _client() -> httpx.Client:
    s = get_settings()
    return httpx.Client(base_url=s.jira_base_url.rstrip("/"), auth=(s.jira_email, s.jira_api_token), timeout=30,
                        headers={"Accept": "application/json"}, transport=transport)


def _check(r: httpx.Response) -> dict | list:
    if r.status_code == 401:
        raise JiraError("Jira didn't accept the email and API token in backend/.env.")
    if r.status_code == 403:
        raise JiraError("This Jira account isn't allowed to see those projects.")
    if r.status_code == 400:
        try:
            msg = "; ".join(r.json().get("errorMessages", []))[:200]
        except ValueError:
            msg = ""
        raise JiraError(f"Jira didn't accept the search (JIRA_JQL){': ' + msg if msg else ''}.")
    if r.status_code >= 300:
        raise JiraError(f"Jira returned an error (HTTP {r.status_code}).")
    return r.json()


def _field_ids(c: httpx.Client) -> dict[str, str]:
    """Find the custom field ids for Sprint and story points; they differ between sites."""
    out = {}
    for f in _check(c.get("/rest/api/3/field")):
        name = (f.get("name") or "").lower()
        if name == "sprint":
            out["sprint"] = f["id"]
        elif name in ("story point estimate", "story points") and "points" not in out:
            out["points"] = f["id"]
    return out


def fetch_issues(jql: str) -> list[dict]:
    with _client() as c:
        ids = _field_ids(c)
        fields = ["summary", "status", "assignee", "labels", "duedate", "priority", "issuetype", "project", "updated", "resolutiondate"]
        fields += [v for v in ids.values()]
        issues, token, seen = [], None, set()
        for _ in range(MAX_PAGES):
            body: dict = {"jql": jql, "fields": fields, "maxResults": 100}
            if token:
                body["nextPageToken"] = token
            data = _check(c.post("/rest/api/3/search/jql", json=body))
            page = data.get("issues", [])
            issues += page
            token = data.get("nextPageToken")
            # stop on the last page, an empty page, or a token we've already used
            if data.get("isLast", not token) or not page or not token or token in seen:
                break
            seen.add(token)
    return [_shape(i, ids) for i in issues]


PRIORITY = {"highest": "high", "high": "high", "medium": "medium", "low": "low", "lowest": "low"}
STATUS = {"new": "open", "indeterminate": "in_progress", "done": "done"}


def _shape(i: dict, ids: dict[str, str]) -> dict:
    f = i.get("fields", {})
    a = f.get("assignee") or {}
    sprints = f.get(ids.get("sprint", ""), None) or []
    sprint = next((s for s in sprints if s.get("state") == "active"), sprints[-1] if sprints else None)
    pts = f.get(ids.get("points", "")) if ids.get("points") else None
    return {
        "key": i["key"], "summary": (f.get("summary") or "")[:200],
        "status": (f.get("status") or {}).get("name"), "category": STATUS.get(((f.get("status") or {}).get("statusCategory") or {}).get("key"), "open"),
        "assignee_id": a.get("accountId"), "assignee_name": a.get("displayName"), "assignee_email": (a.get("emailAddress") or "").lower() or None,
        "due_date": f.get("duedate"), "priority": PRIORITY.get(((f.get("priority") or {}).get("name") or "").lower(), "medium"),
        "type": (f.get("issuetype") or {}).get("name"), "project": (f.get("project") or {}).get("key"),
        "sprint": {"id": sprint.get("id"), "name": sprint.get("name"), "state": sprint.get("state"), "end": (sprint.get("endDate") or "")[:10] or None} if sprint else None,
        "points": float(pts) if isinstance(pts, (int, float)) else None,
        "labels": f.get("labels") or [],
    }


def owner_from_labels(i: dict) -> None:
    """No assignee but a label like owner-meera-iyer: treat "Meera Iyer" as the assignee."""
    prefix = get_settings().jira_owner_label_prefix.lower()
    if i["assignee_id"] or not prefix:
        return
    for lab in i.get("labels", []):
        if lab.lower().startswith(prefix) and len(lab) > len(prefix):
            name = " ".join(w.capitalize() for w in lab[len(prefix):].replace("_", "-").split("-") if w)
            i.update(assignee_id=f"label:{lab.lower()}", assignee_name=name, assignee_email=None)
            return


def match_people(issues: list[dict]) -> dict[str, str | None]:
    """Jira accountId -> employee id. Manual matches win; else email; else exact unique name."""
    db = get_db()
    users = list(db.users.find({"active": True}, {"email": 1, "name": 1}))
    by_email = {u["email"].lower(): u["_id"] for u in users}
    by_name: dict[str, list[str]] = {}
    for u in users:
        by_name.setdefault(u["name"].lower(), []).append(u["_id"])
    out = {}
    for i in issues:
        acc = i["assignee_id"]
        if not acc or acc in out:
            continue
        p = db.jira_people.find_one({"account_id": acc})
        if p and p.get("manual"):
            out[acc] = p.get("user_id")
            continue
        uid = by_email.get(i["assignee_email"] or "") or (by_name.get((i["assignee_name"] or "").lower(), [None, None])[0]
                                                          if len(by_name.get((i["assignee_name"] or "").lower(), [])) == 1 else None)
        db.jira_people.update_one({"account_id": acc}, {"$set": {"display_name": i["assignee_name"], "email": i["assignee_email"], "user_id": uid,
                                                                 "seen_at": datetime.now(timezone.utc)}, "$setOnInsert": {"manual": False}}, upsert=True)
        out[acc] = uid
    return out


def sync() -> dict:
    """Bring issues in and turn matched ones into tasks. Safe to run often."""
    s = get_settings()
    if not s.jira_configured:
        return {"error": "Jira isn't set up. Add JIRA_BASE_URL, JIRA_EMAIL and JIRA_API_TOKEN to backend/.env."}
    if not _lock.acquire(blocking=False):
        return {"busy": True}
    db = get_db()
    try:
        try:
            issues = fetch_issues(s.jira_jql)
        except (JiraError, httpx.HTTPError) as e:
            msg = str(e) if isinstance(e, JiraError) else "Couldn't reach Jira. Check JIRA_BASE_URL and your internet connection."
            db.settings.update_one({"_id": "jira"}, {"$set": {"last_error": msg, "last_error_at": datetime.now(timezone.utc)}}, upsert=True)
            return {"error": msg}
        for i in issues:
            owner_from_labels(i)
        people = match_people(issues)
        now = datetime.now(timezone.utc)
        base = s.jira_base_url.rstrip("/")
        keys = set()
        created = updated = 0
        for i in issues:
            keys.add(i["key"])
            uid = people.get(i["assignee_id"]) if i["assignee_id"] else None
            db.jira_issues.update_one({"key": i["key"]}, {"$set": {**i, "user_id": uid, "synced_at": now}}, upsert=True)
            task = db.tasks.find_one({"source": "jira", "jira_key": i["key"]})
            if not uid:
                if task:  # unassigned or not matched any more
                    db.tasks.delete_one({"_id": task["_id"]})
                continue
            fields = {"user_id": uid, "title": f"{i['key']}: {i['summary']}", "details": " · ".join(x for x in [i["type"], i["status"], i["sprint"]["name"] if i["sprint"] else None] if x),
                      "priority": i["priority"], "due_date": i["due_date"], "status": i["category"], "jira_url": f"{base}/browse/{i['key']}",
                      "jira_status": i["status"], "jira_points": i.get("points"), "jira_sprint": i["sprint"]["name"] if i["sprint"] else None, "updated_at": now,
                      "completed_at": ((task or {}).get("completed_at") or now) if i["category"] == "done" else None}
            if task:
                if task["user_id"] != uid and task.get("google_event_id"):
                    from . import calsync
                    calsync.remove_task_event(task["user_id"], task)
                db.tasks.update_one({"_id": task["_id"]}, {"$set": fields})
                updated += 1
            else:
                db.tasks.insert_one({"_id": uuid.uuid4().hex, "source": "jira", "jira_key": i["key"], "kind": "task", "due_time": None,
                                     "asked_by": None, "created_at": now, **fields})
                created += 1
        # issues that left the search (finished long ago, deleted, moved out of scope)
        gone = [t["_id"] for t in db.tasks.find({"source": "jira", "jira_key": {"$nin": list(keys)}}, {"_id": 1})]
        if gone:
            db.tasks.delete_many({"_id": {"$in": gone}})
        db.jira_issues.delete_many({"key": {"$nin": list(keys)}})
        unmatched = db.jira_people.count_documents({"user_id": None})
        res = {"issues": len(issues), "tasks_created": created, "tasks_updated": updated, "removed": len(gone), "unmatched_people": unmatched}
        db.settings.update_one({"_id": "jira"}, {"$set": {"last_sync_at": now, "last_error": None, "last_result": res}}, upsert=True)
        return res
    finally:
        _lock.release()


class JiraLoop:
    def __init__(self) -> None:
        self._stop = threading.Event()

    def start(self) -> None:
        s = get_settings()
        if s.jira_configured and s.jira_sync_minutes > 0:
            threading.Thread(target=self._run, args=(s.jira_sync_minutes * 60,), daemon=True, name="jira").start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, every: int) -> None:
        first = True
        while first or not self._stop.wait(every):
            first = False
            try:
                r = sync()
                if r.get("error"):
                    log.warning("Jira sync: %s", r["error"])
            except Exception:
                log.exception("Jira sync failed")
