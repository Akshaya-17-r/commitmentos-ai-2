"""Phase 7: Jira sync. Jira's replies are faked with httpx.MockTransport; MongoDB is mongomock."""
import json

import httpx
import pytest

from app import jira
from app.db import get_db

from .conftest import H, post
from .test_phase1 import first_login


def issue(key, summary, cat, assignee=None, due=None, sprint="NP Sprint 24", points=3, prio="High"):
    f = {"summary": summary, "status": {"name": {"new": "To Do", "indeterminate": "In Progress", "done": "Done"}[cat], "statusCategory": {"key": cat}},
         "assignee": assignee, "duedate": due, "priority": {"name": prio}, "issuetype": {"name": "Story"}, "project": {"key": "COM"},
         "customfield_10020": [{"id": 1, "name": sprint, "state": "active", "endDate": "2027-01-08T10:00:00.000Z"}] if sprint else None,
         "customfield_10016": points}
    return {"key": key, "fields": f}


DIVYA = {"accountId": "acc-divya", "displayName": "Divya Dev", "emailAddress": "divya@corp.example.com"}
RAVI = {"accountId": "acc-ravi", "displayName": "Ravi Dev"}  # email hidden by Jira privacy settings
STRANGER = {"accountId": "acc-x", "displayName": "Contractor Joe"}


class FakeJira:
    def __init__(self):
        self.pages = [
            [issue("COM-49", "Rotate API keys", "indeterminate", DIVYA, "2020-01-01"), issue("COM-50", "Fix refund webhook", "new", RAVI)],
            [issue("COM-51", "Vendor contract review", "new", STRANGER), issue("COM-52", "Unassigned spike", "new", None),
             issue("COM-53", "Write runbook", "done", DIVYA, points=2)],
        ]
        self.status = 200
        self.bodies = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"].startswith("Basic ")
        if self.status != 200:
            return httpx.Response(self.status, json={"errorMessages": ["nope"]})
        if req.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[{"id": "customfield_10020", "name": "Sprint"}, {"id": "customfield_10016", "name": "Story point estimate"},
                                             {"id": "summary", "name": "Summary"}])
        assert req.url.path == "/rest/api/3/search/jql" and req.method == "POST"
        body = json.loads(req.content)
        self.bodies.append(body)
        assert "summary" in body["fields"] and "customfield_10020" in body["fields"]
        n = int(body.get("nextPageToken") or 0)
        if n >= len(self.pages):  # Jira sometimes keeps handing back a token: the client must stop
            return httpx.Response(200, json={"issues": [], "nextPageToken": "1", "isLast": False})
        return httpx.Response(200, json={"issues": self.pages[n], "nextPageToken": str(n + 1), "isLast": False})


@pytest.fixture()
def fake(monkeypatch):
    f = FakeJira()
    monkeypatch.setattr(jira, "transport", httpx.MockTransport(f))
    return f


def test_sync_matches_people_and_makes_read_only_tasks(client, org, fake):
    ids, temps = org
    assert post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"}).status_code == 200
    r = post(client, "/api/jira/sync").json()
    assert r["issues"] == 5 and r["tasks_created"] == 3 and r["unmatched_people"] == 1
    assert len(fake.bodies) <= 4  # stopped instead of looping on a repeated token
    people = {p["display_name"]: p for p in client.get("/api/jira/people").json()["items"]}
    assert people["Divya Dev"]["user_name"] == "Divya Dev"  # by email
    assert people["Ravi Dev"]["user_name"] == "Ravi Dev"  # by exact name
    assert people["Contractor Joe"]["user_id"] is None
    # HR matches the contractor to an employee by hand: their issue becomes a task
    r = post(client, "/api/jira/people/acc-x", {"user_id": ids["other"]}).json()
    assert r["sync"]["tasks_created"] == 1
    # Divya sees her Jira work, read-only
    post(client, "/api/auth/logout")
    first_login(client, "E001", temps["e1"], "Divya1234")
    tasks = {t["jira_key"]: t for t in client.get("/api/tasks?state=all").json()["items"]}
    assert set(tasks) == {"COM-49", "COM-53"}
    t = tasks["COM-49"]
    assert t["title"] == "COM-49: Rotate API keys" and t["status"] == "in_progress" and t["overdue"] and t["priority"] == "high"
    assert t["jira_url"] == "https://acme-test.atlassian.net/browse/COM-49" and t["jira_sprint"] == "NP Sprint 24"
    assert tasks["COM-53"]["status"] == "done"
    assert client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}, headers=H).status_code == 403
    assert client.delete(f"/api/tasks/{t['id']}", headers=H).status_code == 403
    assert post(client, "/api/jira/sync").status_code == 403  # only HR syncs by hand
    # the Team Lead sees sprint workload for the team, not other teams
    post(client, "/api/auth/logout")
    first_login(client, "T001", temps["tl"], "Arjun1234")
    sp = client.get("/api/jira/sprints").json()["items"]
    assert len(sp) == 1 and sp[0]["name"] == "NP Sprint 24"
    rows = {p["name"]: p for p in sp[0]["people"]}
    assert set(rows) == {"Divya Dev", "Ravi Dev"}
    assert rows["Divya Dev"] == {"name": "Divya Dev", "todo": 0, "in_progress": 1, "done": 1, "points": 5.0, "points_done": 2.0, "overdue": 1}
    assert client.get("/api/dashboard").json()["sprints"][0]["total"]["todo"] == 1


def test_changes_in_jira_flow_through(client, org, fake):
    ids, temps = org
    post(client, "/api/auth/login", {"identifier": "HR001", "password": "Strong123"})
    post(client, "/api/jira/sync")
    # COM-50 moves from Ravi to Divya; COM-49 disappears from the search
    fake.pages = [[issue("COM-50", "Fix refund webhook", "indeterminate", DIVYA)], [issue("COM-53", "Write runbook", "done", DIVYA)]]
    r = post(client, "/api/jira/sync").json()
    assert r["removed"] == 1
    db = get_db()
    assert db.tasks.find_one({"jira_key": "COM-50"})["user_id"] == ids["e1"]
    assert db.tasks.find_one({"jira_key": "COM-49"}) is None
    # a bad token is reported, and nothing is lost
    fake.status = 401
    r = post(client, "/api/jira/sync")
    assert r.status_code == 409 and "API token" in r.json()["detail"]
    assert client.get("/api/jira/status").json()["last_error"].startswith("Jira didn't accept")
    assert db.tasks.count_documents({"source": "jira"}) == 2
