"""Phase 9: Ollama/Gemini provider switch, LangGraph pipeline, n8n hooks, Jira owner labels.
Ollama, Gemini, n8n and Jira are all faked with httpx.MockTransport; MongoDB is mongomock."""
import hashlib
import hmac
import json
from datetime import datetime, timezone

import httpx
import pytest

from app import ai, events, jira, pipeline
from app.config import get_settings
from app.db import get_db

from .conftest import post
from .test_phase1 import first_login
from .test_phase7 import FakeJira, issue

ANSWER = {"is_work": True, "category": "task_request", "summary": "Asks for the deck.",
          "tasks": [{"title": "Send the QBR deck", "details": "", "kind": "deadline", "due_date": None, "due_time": None, "priority": "high", "asked_by": "Meera"}]}


@pytest.fixture()
def ollama(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "ollama")
    calls = []

    def handler(req):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        body = json.loads(req.content)
        calls.append(body)
        if "tools" in body:
            if body["messages"][-1]["role"] == "user":
                return httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_holidays", "arguments": {"year": 2027}}}]}})
            return httpx.Response(200, json={"message": {"role": "assistant", "content": "<think>hmm</think>No holidays added for 2027 yet."}})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "<think>ok</think>" + json.dumps(ANSWER)}})
    monkeypatch.setattr(ai, "ollama_transport", httpx.MockTransport(handler))
    return calls


def test_ollama_json_and_status(client, ollama):
    out = ai.generate_json("hi", ai.SCHEMA)
    assert out["tasks"][0]["title"] == "Send the QBR deck"
    sent = ollama[0]
    assert sent["model"] == "qwen3:8b" and sent["format"] == ai.SCHEMA and sent["think"] is False and sent["stream"] is False
    st = ai.status()
    assert st["provider"] == "ollama" and st["ollama_running"] and st["ollama_has_model"]


def test_ollama_down_falls_back_to_gemini(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_provider", "ollama")
    monkeypatch.setattr(ai, "ollama_transport", httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused"))))
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(ANSWER)}]}}]})))
    assert ai.generate_json("hi", ai.SCHEMA)["summary"] == "Asks for the deck."
    monkeypatch.setattr(get_settings(), "ai_fallback_to_gemini", False)
    with pytest.raises(ai.AIError, match="Ollama isn't running"):
        ai.generate_json("hi", ai.SCHEMA)


def test_assistant_with_ollama_tools(client, org, ollama):
    ids, temps = org
    first_login(client, "E001", temps["e1"], "Divya1234")
    r = post(client, "/api/assistant/chat", {"messages": [{"role": "user", "text": "holidays next year?"}]}).json()
    assert r["reply"] == "No holidays added for 2027 yet." and r["tools_used"] == ["get_holidays"]
    tool_msg = ollama[-1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_name"] == "get_holidays"


def test_pipeline_triage_and_dedupe(client, org, ollama):
    ids, temps = org
    db = get_db()
    reader = db.users.find_one({"_id": ids["e1"]})
    now = datetime.now(timezone.utc)
    base = {"subject": "QBR", "body": "Please send the QBR deck", "from_name": "Meera", "from_email": "meera@corp.example.com", "received_at": now}
    n = len(ollama)
    assert pipeline.analyse({**base, "bulk": True}, reader)["skipped"] == "bulk"
    assert pipeline.analyse({**base, "from_email": "no-reply@tool.example"}, reader)["skipped"] == "automated"
    assert len(ollama) == n  # neither reached the AI
    res = pipeline.analyse(base, reader)
    assert res["skipped"] is None and [t["title"] for t in res["tasks"]] == ["Send the QBR deck"]
    db.tasks.insert_one({"_id": "x", "user_id": ids["e1"], "title": "send the QBR deck", "status": "open"})
    assert pipeline.analyse(base, reader)["tasks"] == []  # already open


def test_n8n_events_signed_and_intake(client, org, monkeypatch):
    ids, temps = org
    s = get_settings()
    monkeypatch.setattr(s, "n8n_webhook_url", "http://localhost:5678/webhook/commitmentos")
    monkeypatch.setattr(s, "n8n_secret", "shh")
    monkeypatch.setattr(s, "n8n_intake_key", "intake-key-123")
    got = []
    monkeypatch.setattr(events, "transport", httpx.MockTransport(lambda r: got.append(r) or httpx.Response(200)))
    monkeypatch.setattr(events, "sync_mode", True)
    # an automation creates a task for Divya
    bad = client.post("/api/integrations/tasks", json={"employee": "E001", "title": "Submit timesheet"}, headers={"X-CommitmentOS-Key": "wrong"})
    assert bad.status_code == 401
    r = client.post("/api/integrations/tasks", json={"employee": "divya@corp.example.com", "title": "Submit timesheet", "due_date": "2027-01-08",
                                                     "source_label": "Friday reminder"}, headers={"X-CommitmentOS-Key": "intake-key-123"})
    assert r.status_code == 201 and r.json()["employee"]["employee_id"] == "E001"
    # ...which notifies her, and that notification goes out to n8n, signed
    req = got[-1]
    body = req.content
    assert req.headers["X-CommitmentOS-Event"] == "notification.automation"
    assert req.headers["X-CommitmentOS-Signature"] == "sha256=" + hmac.new(b"shh", body, hashlib.sha256).hexdigest()
    data = json.loads(body)
    assert data["data"]["to"]["email"] == "divya@corp.example.com" and "Submit timesheet" in data["data"]["title"]
    # HR sees the deliveries
    assert post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"}).status_code == 200
    st = client.get("/api/integrations/status").json()
    assert st["n8n"]["deliveries"][0]["status"] == 200 and st["n8n"]["intake"]
    first_login  # noqa: B018


def test_jira_owner_labels(client, org, monkeypatch):
    f = FakeJira()
    lab = issue("COM-50", "Approve Divya's leave", "new", None)
    lab["fields"]["labels"] = ["demo", "owner-divya-dev"]
    f.pages = [[lab]]
    monkeypatch.setattr(jira, "transport", httpx.MockTransport(f))
    post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"})
    r = post(client, "/api/jira/sync").json()
    assert r["tasks_created"] == 1
    t = get_db().tasks.find_one({"jira_key": "COM-50"})
    assert t["user_id"] == org[0]["e1"]
