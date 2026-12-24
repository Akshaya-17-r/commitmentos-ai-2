"""Phase 2: Gmail connection, AI email analysis, tasks.

Google and Gemini are NOT called. Their HTTP replies are faked with httpx.MockTransport, so these
tests check this app's logic only, not the real services.
"""
import base64
import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app import ai, google, mailsync
from app.db import get_db
from app.routers import gmail as gmail_router

from .conftest import H, post
from .test_phase1 import first_login, sign_in

TODAY = date.today()
FRIDAY = (TODAY + timedelta(days=3)).isoformat()


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def msg(mid, sender, subject, body, mime="text/plain"):
    return {"id": mid, "threadId": "t" + mid, "snippet": body[:50], "labelIds": ["INBOX"], "internalDate": "1766400000000",
            "payload": {"mimeType": "multipart/alternative", "headers": [
                {"name": "From", "value": sender}, {"name": "To", "value": "Divya <divya.dev@gmail.example>"},
                {"name": "Subject", "value": subject}, {"name": "Date", "value": "Mon, 21 Dec 2026 10:00:00 +0530"}],
                "parts": [{"mimeType": mime, "body": {"data": b64(body)}}]}}


class FakeGoogle:
    def __init__(self):
        self.messages = {
            "m1": msg("m1", "Arjun Lead <arjun@corp.example.com>", "Q3 report",
                      "Hi Divya,\nPlease send the Q3 report to Meera by Friday.\nThanks\n\nOn Mon, Arjun wrote:\n> old request: fix login"),
            "m2": msg("m2", "Deals <news@shop.example>", "50% off!", "<p>Big <b>sale</b> today</p>", "text/html"),
            "m3": msg("m3", "Divya <divya.dev@gmail.example>", "Note to self", "Buy milk"),
        }
        self.listed = ["m1", "m2", "m3"]
        self.revoked = []
        self.calls = []
        self.scope = google.SCOPES
        self.events: dict[str, dict] = {}  # Google Calendar, by event id
        self.n = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(str(req.url))
        if req.url.path == "/token":
            form = parse_qs(req.content.decode())
            if form["grant_type"][0] == "authorization_code":
                assert form["code"][0] == "good-code"
                return httpx.Response(200, json={"access_token": "at", "refresh_token": "rt-secret", "scope": self.scope})
            assert form["refresh_token"][0] == "rt-secret"
            return httpx.Response(200, json={"access_token": "at"})
        if req.url.path == "/revoke":
            self.revoked.append(parse_qs(req.content.decode())["token"][0])
            return httpx.Response(200)
        assert req.headers["authorization"] == "Bearer at"
        if "/calendar/v3/" in req.url.path:
            return self.calendar(req)
        if req.url.path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": "Divya.Dev@gmail.example"})
        if req.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": i} for i in self.listed]})
        mid = req.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=self.messages[mid])


    def calendar(self, req: httpx.Request) -> httpx.Response:
        tail = req.url.path.split("/events", 1)[1].strip("/")
        if req.method == "GET":
            return httpx.Response(200, json={"items": list(self.events.values())})
        if req.method == "POST":
            self.n += 1
            ev = {**json.loads(req.content), "id": f"ev{self.n}", "htmlLink": f"https://calendar.google.com/ev{self.n}"}
            self.events[ev["id"]] = ev
            return httpx.Response(200, json=ev)
        if tail not in self.events:
            return httpx.Response(404, json={"error": {"message": "Not Found"}})
        if req.method == "PATCH":
            self.events[tail].update(json.loads(req.content))
            return httpx.Response(200, json=self.events[tail])
        del self.events[tail]
        return httpx.Response(204)


class FakeGemini:
    def __init__(self):
        self.prompts = []
        self.status = 200

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["x-goog-api-key"] == "test-gemini-key"
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "API key not valid"}})
        prompt = json.loads(req.content)["contents"][0]["parts"][0]["text"]
        self.prompts.append(prompt)
        if "Q3 report" in prompt:
            ans = {"is_work": True, "category": "task_request", "summary": "Arjun asks for the Q3 report by Friday.",
                   "tasks": [{"title": "Send Q3 report to Meera", "details": "Arjun needs it by Friday.", "kind": "deadline",
                              "due_date": FRIDAY, "due_time": "18:00", "priority": "high", "asked_by": "Arjun"},
                             {"title": "Bad date task", "details": "", "kind": "weird", "due_date": "next week",
                              "due_time": "25:99", "priority": "urgent", "asked_by": None}]}
        else:
            ans = {"is_work": False, "category": "newsletter_or_promo", "summary": "A shop sale.",
                   "tasks": [{"title": "Should be dropped", "details": "", "kind": "task", "due_date": None, "due_time": None, "priority": "low", "asked_by": None}]}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(ans)}]}}]})


@pytest.fixture()
def fakes(monkeypatch):
    g, m = FakeGoogle(), FakeGemini()
    monkeypatch.setattr(google, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(ai, "transport", httpx.MockTransport(m))
    # run the inbox check right away instead of in a background thread
    monkeypatch.setattr(gmail_router, "_start_sync", mailsync.sync_user)
    return g, m


def connect(c):
    url = post(c, "/api/gmail/connect").json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == [google.SCOPES] and q["access_type"] == ["offline"]
    r = c.get(f"/api/gmail/callback?state={q['state'][0]}&code=good-code", follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


@pytest.fixture()
def divya(client, org):
    ids, temps = org
    first_login(client, "E001", temps["e1"], "Divya1234")
    return ids


def test_status_before_connecting(client, divya):
    s = client.get("/api/gmail/status").json()
    assert s["gmail_configured"] and s["ai_configured"] and not s["connected"] and s["missing"] == []


def test_connect_and_first_check_creates_tasks(client, divya, fakes):
    g, m = fakes
    assert connect(client) == "/email?gmail=connected&calendar=1&mail=1"
    s = client.get("/api/gmail/status").json()
    assert s["connected"] and s["email"] == "divya.dev@gmail.example" and s["last_error"] is None
    db = get_db()
    acct = db.gmail_accounts.find_one({})
    assert "rt-secret" not in json.dumps(acct, default=str)  # refresh token stored encrypted
    emails = client.get("/api/emails?view=all").json()["items"]
    assert {e["subject"] for e in emails} == {"Q3 report", "50% off!"}  # mail from self skipped
    assert all("body" not in e for e in db.emails.find({}))  # full text removed after analysis
    assert "old request" not in m.prompts[0] and "Please send the Q3 report" in m.prompts[0]  # quoted reply dropped
    work = client.get("/api/emails").json()["items"]
    assert len(work) == 1 and work[0]["summary"].startswith("Arjun")
    tasks = client.get("/api/tasks").json()["items"]
    assert [t["title"] for t in tasks] == ["Send Q3 report to Meera", "Bad date task"]
    good, bad = tasks
    assert good["due_date"] == FRIDAY and good["due_time"] == "18:00" and good["priority"] == "high" and good["source"] == "gmail"
    assert good["email_subject"] == "Q3 report"
    assert bad["due_date"] is None and bad["due_time"] is None and bad["kind"] == "task" and bad["priority"] == "medium"


def test_second_check_adds_no_duplicates(client, divya, fakes):
    connect(client)
    before = (get_db().emails.count_documents({}), get_db().tasks.count_documents({}))
    assert post(client, "/api/gmail/sync").status_code == 202
    assert (get_db().emails.count_documents({}), get_db().tasks.count_documents({})) == before


def test_bad_state_and_signed_out_callback(client, divya, fakes):
    r = client.get("/api/gmail/callback?state=forged&code=good-code", follow_redirects=False)
    assert "gmail_error" in r.headers["location"]
    post(client, "/api/gmail/connect")
    post(client, "/api/auth/logout")
    r = client.get("/api/gmail/callback?state=x&code=good-code", follow_redirects=False)
    assert "signed+out" in r.headers["location"]
    assert get_db().gmail_accounts.count_documents({}) == 0


def test_ai_failure_keeps_emails_for_later(client, divya, fakes):
    g, m = fakes
    m.status = 403
    connect(client)
    s = client.get("/api/gmail/status").json()
    # The newsletter may be skipped by rules before the AI is asked (it depends on which email is older),
    # but the work email must wait for the AI, and the AI key problem must be shown.
    assert "API key" in s["last_error"] and s["waiting"] >= 1
    assert "Q3 report" in [e["subject"] for e in client.get("/api/emails?view=waiting").json()["items"]]
    assert client.get("/api/tasks").json()["items"] == []
    m.status = 200
    eid = client.get("/api/emails?view=waiting").json()["items"][0]["id"]
    assert post(client, f"/api/emails/{eid}/retry").status_code == 200
    assert len(client.get("/api/tasks").json()["items"]) == 2


def test_tasks_are_private_and_editable(client, org, divya, fakes):
    ids, temps = org
    connect(client)
    t = client.get("/api/tasks").json()["items"][0]
    r = client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}, headers=H)
    assert r.json()["status"] == "done" and r.json()["completed_at"]
    r = post(client, "/api/tasks", {"title": "Book team lunch", "due_date": TODAY.isoformat(), "due_time": "13:00"})
    assert r.status_code == 201 and r.json()["source"] == "manual"
    assert post(client, "/api/tasks", {"title": "x", "due_time": "1pm"}).status_code == 422
    assert {x["title"] for x in client.get("/api/tasks?state=all").json()["items"]} == {"Send Q3 report to Meera", "Bad date task", "Book team lunch"}
    # Team Lead sees counts for Divya, never titles, and can't touch her tasks
    post(client, "/api/auth/logout")
    first_login(client, "T001", temps["tl"], "Arjun1234")
    assert client.get("/api/tasks").json()["items"] == []
    assert client.patch(f"/api/tasks/{t['id']}", json={"status": "open"}, headers=H).status_code == 404
    assert client.delete(f"/api/tasks/{t['id']}", headers=H).status_code == 404
    d = client.get("/api/dashboard").json()
    row = next(w for w in d["workload"] if w["name"] == "Divya Dev")
    assert row["open"] == 2 and row["gmail_connected"] and row["done_7d"] == 1
    assert "Q3" not in json.dumps(d)


def test_disconnect_revokes_and_forgets_mail(client, divya, fakes):
    g, _ = fakes
    connect(client)
    assert post(client, "/api/gmail/disconnect").json() == {"ok": True}
    assert g.revoked == ["rt-secret"]
    assert get_db().gmail_accounts.count_documents({}) == 0 and get_db().emails.count_documents({}) == 0
    assert len(client.get("/api/tasks").json()["items"]) == 2  # tasks stay


def test_html_body_and_quotes():
    payload = {"mimeType": "text/html", "body": {"data": b64("<div>Hello<br>Please <b>review</b> PR&nbsp;42</div><style>x{}</style>")}}
    assert google.body_text(payload) == "Hello\nPlease review PR 42"


def test_clean_limits_ai_output():
    raw = {"is_work": True, "summary": "x" * 999, "tasks": [{"title": f"T{i}", "due_date": "2099-01-01"} for i in range(9)]}
    out = ai.clean(raw, TODAY)
    assert len(out["tasks"]) == 5 and len(out["summary"]) == 300
    assert all(t["due_date"] is None for t in out["tasks"])  # far-off dates are not trusted
