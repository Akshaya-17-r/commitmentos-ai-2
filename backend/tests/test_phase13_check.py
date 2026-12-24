"""Go-live check: each service gets one real-shaped call (faked here), the report says what to fix, and never holds a secret."""
import json

import httpx

from app import ai, doctor, events, jira, slack, teams
from app.config import get_settings

from .conftest import post
from .test_phase10 import as_, people


def test_check_reports_and_never_leaks_secrets(client, org, monkeypatch, tmp_path):
    s = get_settings()
    monkeypatch.setattr(doctor, "REPORT", tmp_path / "report.json")
    monkeypatch.setattr(s, "slack_bot_token", "xoxb-SECRET-bot")
    monkeypatch.setattr(s, "slack_app_token", "")
    monkeypatch.setattr(s, "slack_digest_channel", "CDIG")
    monkeypatch.setattr(s, "teams_workflow_url", "https://flow.example.com/SECRET-sig")
    monkeypatch.setattr(s, "ms_client_id", "app-id")
    monkeypatch.setattr(s, "ms_client_secret", "SECRET-ms")
    monkeypatch.setattr(s, "ms_tenant", "tenant-1")
    monkeypatch.setattr(s, "n8n_webhook_url", "http://localhost:5678/webhook/commitmentos")
    monkeypatch.setattr(s, "n8n_secret", "SECRET-n8n")

    def fake_slack(req):
        m = req.url.path.rsplit("/", 1)[-1]
        if m == "auth.test":
            return httpx.Response(200, json={"ok": True, "user": "commitmentos", "team": "Acme"})
        if m == "conversations.info":
            return httpx.Response(200, json={"ok": True, "channel": {"name": "general", "is_member": False}})
        return httpx.Response(200, json={"ok": False, "error": "unknown"})
    monkeypatch.setattr(slack, "transport", httpx.MockTransport(fake_slack))
    monkeypatch.setattr(teams, "transport", httpx.MockTransport(lambda r: httpx.Response(401, json={"error_description": "AADSTS7000215: Invalid client secret provided."})))
    monkeypatch.setattr(jira, "transport", httpx.MockTransport(lambda r: httpx.Response(401)))
    monkeypatch.setattr(events, "transport", httpx.MockTransport(lambda r: httpx.Response(404)))
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})))
    people(client, org)
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/integrations/check", {}).status_code == 403
    as_(client, "hr001", "Strong123")
    rep = post(client, "/api/integrations/check", {}).json()
    by = {c["name"]: c for c in rep["checks"]}
    assert by["Settings"]["state"] == "warn" and "REQUIRE_2FA_ROLES" in by["Settings"]["fix"] and by["Database"]["state"] == "ok"
    assert by["AI · Gemini"]["state"] == "ok"
    assert by["Jira"]["state"] == "fail" and "API token" in by["Jira"]["detail"]
    assert by["Slack · bot"]["state"] == "ok" and by["Slack · /commitment and buttons"]["state"] == "warn"
    assert by["Slack · digest channel"]["state"] == "fail" and "/invite @CommitmentOS" in by["Slack · digest channel"]["fix"]
    assert by["Teams · reading chats"]["state"] == "fail" and "secret" in by["Teams · reading chats"]["detail"]
    assert by["n8n"]["state"] == "fail" and "Active" in by["n8n"]["fix"]
    assert by["Google (Gmail + Calendar)"]["state"] == "warn"
    saved = (tmp_path / "report.json").read_text()
    assert json.loads(saved)["summary"] == rep["summary"]
    for secret in ("SECRET-bot", "SECRET-sig", "SECRET-ms", "SECRET-n8n", "xoxb-", s.jwt_secret, s.gemini_api_key or "unused-key", s.token_encryption_key):
        assert secret not in saved
