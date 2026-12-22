"""Phase 8: AI assistant. Gemini is faked by a scripted MockTransport; MongoDB is mongomock."""
import json
from datetime import date, timedelta

import httpx
import pytest

from app import ai
from app.db import get_db

from .conftest import post
from .test_phase1 import first_login

TODAY = date.today()
MON = TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 + 7)


class Script:
    """Replies in order. A reply is either text or a list of function calls."""
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, req):
        body = json.loads(req.content)
        self.requests.append(body)
        r = self.replies.pop(0)
        parts = [{"text": r}] if isinstance(r, str) else [{"functionCall": {"name": n, "args": a}, "thoughtSignature": "sig"} for n, a in r]
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}}]})


@pytest.fixture()
def script(monkeypatch):
    def use(*replies):
        s = Script(*replies)
        monkeypatch.setattr(ai, "transport", httpx.MockTransport(s))
        return s
    return use


def ask(c, text, history=()):
    return post(c, "/api/assistant/chat", {"messages": [*history, {"role": "user", "text": text}]})


def test_reads_own_data_and_never_writes_without_confirm(client, org, script):
    ids, temps = org
    first_login(client, "E001", temps["e1"], "Divya1234")
    post(client, "/api/tasks", {"title": "Send Q3 report", "due_date": TODAY.isoformat()})
    s = script([("get_my_tasks", {"which": "today"})], "You have one task today: Send Q3 report.")
    r = ask(client, "what's due today?").json()
    assert r["reply"].startswith("You have one task") and r["tools_used"] == ["get_my_tasks"]
    sent = s.requests[1]["contents"]
    assert sent[1]["parts"][0]["thoughtSignature"] == "sig"  # model turn passed back unchanged
    fr = sent[2]["parts"][0]["functionResponse"]
    assert fr["name"] == "get_my_tasks" and fr["response"]["tasks"][0]["title"] == "Send Q3 report"
    names = {d["name"] for d in s.requests[0]["tools"][0]["functionDeclarations"]}
    assert "propose_assign_task" not in names and "get_team_workload" not in names  # employees get no lead tools
    # applying for leave is only proposed
    s = script([("propose_leave", {"type": "casual", "start_date": MON.isoformat(), "end_date": (MON + timedelta(days=1)).isoformat(), "reason": "Family function"})],
               "I've prepared the request. Press Confirm to send it.")
    r = ask(client, "apply casual leave next monday and tuesday for a family function").json()
    assert len(r["actions"]) == 1 and "2 working days" in r["actions"][0]["summary"] and "Arjun Lead" in r["actions"][0]["summary"]
    assert get_db().leaves.count_documents({}) == 0
    a = r["actions"][0]["id"]
    res = post(client, f"/api/assistant/actions/{a}/confirm", {}).json()
    assert res["done"] and "Arjun Lead" in res["message"]
    assert get_db().leaves.find_one({})["status"] == "pending"
    assert post(client, f"/api/assistant/actions/{a}/confirm", {}).status_code == 404  # only once
    # someone else can't confirm my action
    script([("propose_task", {"title": "Book cab", "due_date": TODAY.isoformat()})], "Press Confirm.")
    a2 = ask(client, "remind me to book a cab today").json()["actions"][0]["id"]
    post(client, "/api/auth/logout")
    first_login(client, "E002", temps["e2"], "Ravi12345")
    assert post(client, f"/api/assistant/actions/{a2}/confirm", {}).status_code == 404


def test_lead_tools_and_name_resolution(client, org, script):
    ids, temps = org
    first_login(client, "T001", temps["tl"], "Arjun1234")
    s = script([("propose_assign_task", {"person": "ravi", "title": "Update runbook", "due_date": MON.isoformat()})], "Press Confirm to assign it.")
    r = ask(client, "give ravi the runbook update for next monday").json()
    assert r["actions"][0]["summary"].startswith("Assign \u201cUpdate runbook\u201d to Ravi Dev")
    assert "get_team_workload" in {d["name"] for d in s.requests[0]["tools"][0]["functionDeclarations"]}
    assert post(client, f"/api/assistant/actions/{r['actions'][0]['id']}/confirm", {}).json()["done"]
    assert get_db().tasks.find_one({"title": "Update runbook"})["user_id"] == ids["e2"]
    # "Dev" matches two people: the tool says so instead of guessing
    script([("propose_assign_task", {"person": "dev", "title": "x y"})], "Which one?")
    r = ask(client, "assign dev a task").json()
    assert r["actions"] == []
    # someone outside the team can't be assigned
    script([("propose_assign_task", {"person": "Outside Person", "title": "x y"})], "I can't.")
    assert ask(client, "assign outside person").json()["actions"] == []
    script([("get_team_workload", {})], "Ravi has 1 open task.")
    assert ask(client, "how is my team doing").json()["reply"] == "Ravi has 1 open task."


def test_no_key_and_tool_errors(client, org, script, monkeypatch):
    ids, temps = org
    first_login(client, "E001", temps["e1"], "Divya1234")
    s = script([("get_team_workload", {})], "Sorry, that's only for leads.")
    r = ask(client, "show team workload").json()
    assert "isn't available" in s.requests[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["error"]
    from app.config import get_settings
    monkeypatch.setattr(type(get_settings()), "ai_configured", property(lambda self: False))
    assert ask(client, "hi").status_code == 503
    assert r["reply"]
