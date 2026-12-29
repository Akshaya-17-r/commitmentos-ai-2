"""Tests run against an in-memory stand-in for MongoDB (mongomock), never a real database."""
import os

os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 40)
os.environ.setdefault("MONGODB_DB", "commitmentos_test")
# Phase 2 settings with fake values. Google and Gemini are never called: tests swap in fake HTTP replies.
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("GEMINI_API_KEY", "test-gemini-key")
os.environ.setdefault("AI_DISCOVER_MODELS", "false")
os.environ["GROQ_API_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", "q2JZ5V7bWm2rX3s9Yt0uPa1kLdEfGhIjKlMnOpQrStU=")
os.environ.setdefault("GMAIL_SYNC_MINUTES", "0")
os.environ.setdefault("FOLLOWUP_MINUTES", "0")
os.environ.setdefault("JIRA_BASE_URL", "https://acme-test.atlassian.net")
os.environ.setdefault("JIRA_EMAIL", "bot@example.com")
os.environ.setdefault("JIRA_API_TOKEN", "test-jira-token")
os.environ.setdefault("JIRA_SYNC_MINUTES", "0")
os.environ.setdefault("GOOGLE_DRIVE_ENABLED", "false")  # Phase 2 tests check the exact Google scopes; Drive is tested in Phase 16

import mongomock  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402

H = {"X-Requested-With": "CommitmentOS"}


@pytest.fixture()
def client():
    db.connect(mongomock.MongoClient(tz_aware=True))
    from app.main import create_app
    with TestClient(create_app()) as c:
        db.connect(mongomock.MongoClient(tz_aware=True))  # fresh, empty database for every test
        yield c


def post(c, url, json=None):
    return c.post(url, json=json, headers=H)


@pytest.fixture()
def org(client):
    """First-run HR account plus a small org: manager -> team lead -> two employees."""
    r = post(client, "/api/auth/setup", {"employee_id": "hr001", "name": "Asha HR", "email": "asha@corp.example.com",
                                         "phone": "+91 98765 43210", "password": "Strong123"})
    assert r.status_code == 201, r.text
    ids, temps = {}, {}

    def add(key, **body):
        r = post(client, "/api/users", body)
        assert r.status_code == 201, r.text
        ids[key] = r.json()["user"]["id"]
        temps[key] = r.json()["temporary_password"]

    add("mgr", employee_id="M001", name="Meera Manager", email="meera@corp.example.com", role="manager", department="Engineering", designation="Engineering Manager")
    add("tl", employee_id="T001", name="Arjun Lead", email="arjun@corp.example.com", role="team_lead", department="Engineering", designation="Tech Lead", manager_id=ids["mgr"])
    add("e1", employee_id="E001", name="Divya Dev", email="divya@corp.example.com", phone="9000000001", role="employee", department="Engineering", designation="Developer", team_lead_id=ids["tl"])
    add("e2", employee_id="E002", name="Ravi Dev", email="ravi@corp.example.com", role="employee", department="Engineering", designation="Developer", team_lead_id=ids["tl"])
    add("other", employee_id="E099", name="Outside Person", email="out@corp.example.com", role="employee", department="Sales", designation="Executive")
    post(client, "/api/auth/logout")
    return ids, temps


@pytest.fixture(autouse=True)
def _fresh_ai_cooldowns():
    """Each test starts with no AI provider marked busy by an earlier test."""
    from app import ai
    ai._cooldown.clear()
    ai._models_cache.clear()
    yield
    ai._cooldown.clear()
    ai._models_cache.clear()
