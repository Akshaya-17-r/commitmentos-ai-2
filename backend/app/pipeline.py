"""The message-to-task pipeline, as a LangGraph graph.

    triage ──(bulk / automated mail)──────────────────────────► END
       │
       └──► extract (AI) ──► validate ──► dedupe ──► END

- triage: cheap checks first, so newsletters and automated notices never reach the AI.
- extract: one AI call (Gemini or Ollama) that classifies the message and lists the reader's tasks.
- validate: every field the AI wrote is checked again (dates, times, kinds, at most 5 tasks).
- dedupe: drops tasks this person already has open with the same title.

The same graph serves email now and chat messages (Slack, Teams) later: the input is a
plain "message" dict with a `source`.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph

from . import ai
from .config import get_settings
from .db import get_db


class State(TypedDict, total=False):
    message: dict  # subject, body, from_name, from_email, to, cc, received_at, source, bulk
    reader: dict  # the user: _id, name, email
    skip_reason: str | None
    raw: dict
    result: dict  # is_work, category, summary, tasks


AUTOMATED = re.compile(r"^(no-?reply|do-?not-?reply|notifications?|mailer-daemon|bounce|news(letter)?|marketing|alerts?)@", re.I)


def triage(state: State) -> State:
    m = state["message"]
    if m.get("bulk"):
        return {"skip_reason": "bulk", "result": {"is_work": False, "category": "newsletter_or_promo", "summary": "Mailing-list or bulk mail.", "tasks": []}}
    if AUTOMATED.match(m.get("from_email") or "") and m.get("source", "gmail") in ("gmail", "outlook"):
        return {"skip_reason": "automated", "result": {"is_work": False, "category": "fyi", "summary": "Automated notification.", "tasks": []}}
    if len((m.get("body") or m.get("snippet") or "").strip()) < 3 and len(m.get("subject") or "") < 3:
        return {"skip_reason": "empty", "result": {"is_work": False, "category": "other", "summary": "Empty message.", "tasks": []}}
    return {"skip_reason": None}


def extract(state: State) -> State:
    m, reader = state["message"], state["reader"]
    s = get_settings()
    tz = ZoneInfo(s.timezone)
    now = datetime.now(tz)
    source = {"gmail": "email", "outlook": "email", "slack": "Slack message", "teams": "Microsoft Teams message"}.get(m.get("source", "gmail"), "message")
    prompt = ai.PROMPT.replace("Read the email between the markers", f"Read the {source} between the markers").format(
        reader=reader["name"], reader_email=reader["email"], today=now.date().isoformat(), weekday=now.strftime("%A"), tz=s.timezone,
        sender=f'{m.get("from_name") or ""} <{m.get("from_email") or ""}>', to=m.get("to", ""), cc=m.get("cc", ""),
        sent=m["received_at"].astimezone(tz).strftime("%Y-%m-%d %H:%M"), subject=m.get("subject") or "(chat message)",
        body=(m.get("body") or m.get("snippet") or "")[:6000])
    return {"raw": ai.generate_json(prompt, ai.SCHEMA)}


def validate(state: State) -> State:
    tz = ZoneInfo(get_settings().timezone)
    return {"result": ai.clean(state.get("raw") or {}, datetime.now(tz).date())}


def dedupe(state: State) -> State:
    res = dict(state["result"])
    open_titles = {t["title"].strip().lower() for t in get_db().tasks.find(
        {"user_id": state["reader"]["_id"], "status": {"$in": ["open", "in_progress", "blocked"]}}, {"title": 1})}
    seen: set[str] = set()
    kept = []
    for t in res.get("tasks", []):
        key = t["title"].strip().lower()
        if key in open_titles or key in seen:
            continue
        seen.add(key)
        kept.append(t)
    res["tasks"] = kept
    return {"result": res}


def _route(state: State) -> str:
    return "skip" if state.get("skip_reason") else "extract"


def build():
    g = StateGraph(State)
    g.add_node("triage", triage)
    g.add_node("extract", extract)
    g.add_node("validate", validate)
    g.add_node("dedupe", dedupe)
    g.add_edge(START, "triage")
    g.add_conditional_edges("triage", _route, {"skip": END, "extract": "extract"})
    g.add_edge("extract", "validate")
    g.add_edge("validate", "dedupe")
    g.add_edge("dedupe", END)
    return g.compile()


_graph: Any = None


def analyse(message: dict, reader: dict) -> dict:
    """Run the graph. Raises ai.AIError if the AI step fails (the caller retries later)."""
    global _graph
    if _graph is None:
        _graph = build()
    out = _graph.invoke({"message": message, "reader": reader})
    res = out["result"]
    res["skipped"] = out.get("skip_reason")
    return res
