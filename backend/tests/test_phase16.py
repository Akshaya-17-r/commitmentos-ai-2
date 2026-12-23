"""Phase 16: Zoom, Outlook mail and calendar, Google Drive and Notion. Every outside service is a fake."""
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import httpx
import pytest

from app import ai, doctor, google, notion, teams, zoom
from app.config import get_settings
from app.db import get_db

from .conftest import post
from .test_phase2 import connect, fakes  # noqa: F401  (fixture)
from .test_phase6 import D, as_, people
from .test_phase12 import TASK_JSON, gemini


class FakeZoom:
    def __init__(self):
        self.created, self.deleted, self.tokens = [], [], 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "zoom.us":
            assert req.url.params["grant_type"] == "account_credentials" and req.url.params["account_id"] == "acc-1"
            assert req.headers["authorization"].startswith("Basic ")
            self.tokens += 1
            return httpx.Response(200, json={"access_token": "zt", "expires_in": 3600})
        assert req.headers["authorization"] == "Bearer zt"
        if req.method == "POST" and req.url.path == "/v2/users/me/meetings":
            b = json.loads(req.content)
            self.created.append(b)
            return httpx.Response(201, json={"id": 987654, "join_url": "https://zoom.us/j/987654?pwd=x", "password": "x"})
        if req.method == "DELETE":
            self.deleted.append(req.url.path)
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def zoom_on(monkeypatch):
    s = get_settings()
    for k, v in (("zoom_account_id", "acc-1"), ("zoom_client_id", "zc"), ("zoom_client_secret", "zs")):
        monkeypatch.setattr(s, k, v)
    fake = FakeZoom()
    monkeypatch.setattr(zoom, "transport", httpx.MockTransport(fake))
    zoom._token.update(value=None, until=0)  # noqa: SLF001
    return fake


def test_meeting_with_zoom_link_and_cancel(client, org, zoom_on, monkeypatch):
    ids = people(client, org)
    as_(client, "T001", "Arjun1234")
    body = {"title": "Refund API review", "agenda": "Walk through the design", "required": [ids["e1"]], "date": D(1), "start": "11:00", "duration": 45, "video": "zoom"}
    r = post(client, "/api/meetings", body).json()
    m = r["meeting"]
    assert m["video"] == "zoom" and m["meet"] == "https://zoom.us/j/987654?pwd=x"
    z = zoom_on.created[0]
    assert z["topic"] == "Refund API review" and z["duration"] == 45 and z["start_time"] == f"{D(1)}T11:00:00" and z["timezone"] == get_settings().timezone
    post(client, "/api/meetings", {**body, "start": "15:00"})
    assert zoom_on.tokens == 1  # the token is reused until it expires
    assert client.delete(f"/api/meetings/{m['id']}", headers={"X-Requested-With": "CommitmentOS"}).json()["ok"]
    assert zoom_on.deleted == ["/v2/meetings/987654"]
    monkeypatch.setattr(get_settings(), "zoom_account_id", "")
    assert post(client, "/api/meetings", {**body, "start": "16:00"}).status_code == 409  # Zoom asked for but not set up


def test_zoom_failure_still_books_and_says_so(client, org, monkeypatch):
    ids = people(client, org)
    s = get_settings()
    for k, v in (("zoom_account_id", "acc-1"), ("zoom_client_id", "zc"), ("zoom_client_secret", "wrong")):
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(zoom, "transport", httpx.MockTransport(lambda r: httpx.Response(400, json={"reason": "Invalid client_id or client_secret"})))
    zoom._token.update(value=None, until=0)  # noqa: SLF001
    as_(client, "T001", "Arjun1234")
    r = post(client, "/api/meetings", {"title": "Standup", "required": [ids["e1"]], "date": D(2), "start": "10:00", "duration": 15, "video": "zoom"}).json()
    assert r["meeting"]["meet"] is None and "No Zoom link" in r["note"] and "Invalid client_id" in r["note"]


# ---------------------------------------------------------------- Outlook

class FakeGraph:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        self.mail = [
            {"id": "o1", "conversationId": "c1", "subject": "Refund report", "from": {"emailAddress": {"name": "Meera Iyer", "address": "meera@corp.example.com"}},
             "toRecipients": [{"emailAddress": {"address": "divya@corp.example.com"}}], "ccRecipients": [], "receivedDateTime": self.iso(now - timedelta(hours=2)),
             "bodyPreview": "Please send...", "body": {"contentType": "text", "content": "Divya, please send me the refund report by Tuesday."}, "internetMessageHeaders": []},
            {"id": "o2", "subject": "Weekly newsletter", "from": {"emailAddress": {"name": "News", "address": "news@vendor.example.com"}}, "receivedDateTime": self.iso(now - timedelta(hours=1)),
             "body": {"content": "Deals!"}, "internetMessageHeaders": [{"name": "List-Unsubscribe", "value": "<mailto:x>"}]},
            {"id": "o3", "subject": "Draft", "isDraft": True, "from": {"emailAddress": {"address": "divya@corp.example.com"}}, "receivedDateTime": self.iso(now), "body": {"content": ""}},
        ]
        d = (now + timedelta(days=1)).replace(hour=5, minute=0, second=0, microsecond=0)  # 10:30 in India
        self.events = [
            {"id": "e1", "subject": "Customer call", "start": {"dateTime": d.strftime("%Y-%m-%dT%H:%M:%S.0000000")}, "end": {"dateTime": (d + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.0000000")},
             "isAllDay": False, "showAs": "busy", "webLink": "https://outlook.office.com/e1", "responseStatus": {"response": "accepted"}},
            {"id": "e2", "subject": "Focus (free)", "start": {"dateTime": d.strftime("%Y-%m-%dT%H:%M:%S")}, "end": {"dateTime": (d + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")}, "isAllDay": False, "showAs": "free"},
            {"id": "e3", "subject": "Declined", "start": {"dateTime": d.strftime("%Y-%m-%dT%H:%M:%S")}, "end": {"dateTime": d.strftime("%Y-%m-%dT%H:%M:%S")}, "responseStatus": {"response": "declined"}},
        ]
        self.seen_filters = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "login.microsoftonline.com":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            assert "Mail.Read" in form["scope"] and "Calendars.Read" in form["scope"]
            return httpx.Response(200, json={"access_token": "at", "refresh_token": "rt", "scope": "User.Read Mail.Read Calendars.Read"})
        p = req.url.path
        if p == "/v1.0/me":
            return httpx.Response(200, json={"id": "MS-DIVYA", "mail": "divya@corp.example.com"})
        if p == "/v1.0/me/mailFolders/inbox/messages":
            assert req.headers["prefer"] == 'outlook.body-content-type="text"'
            self.seen_filters.append(req.url.params["$filter"])
            return httpx.Response(200, json={"value": self.mail})
        if p == "/v1.0/me/calendarView":
            assert req.headers["prefer"] == 'outlook.timezone="UTC"'
            return httpx.Response(200, json={"value": self.events})
        if p == "/v1.0/me/chats":
            raise AssertionError("chats weren't allowed, so they must not be read")
        return httpx.Response(404)


def test_outlook_mail_and_calendar(client, org, monkeypatch):
    ids = people(client, org)
    s = get_settings()
    for k, v in (("ms_client_id", "ms"), ("ms_client_secret", "sec"), ("ms_features", "mail,calendar")):
        monkeypatch.setattr(s, k, v)
    g = FakeGraph()
    monkeypatch.setattr(teams, "transport", httpx.MockTransport(g))
    monkeypatch.setattr(ai, "transport", gemini())
    as_(client, "E001", "Divya1234")
    url = post(client, "/api/teams/connect", {}).json()["url"]
    q = parse_qs(url.split("?", 1)[1])
    assert q["scope"] == ["offline_access User.Read Mail.Read Calendars.Read"]  # only what HR switched on
    assert client.get(f"/api/teams/callback?state={q['state'][0]}&code=c", follow_redirects=False).headers["location"] == "/profile?teams=connected"
    db = get_db()
    mails = {e["subject"]: e for e in db.emails.find({"user_id": ids["e1"], "source": "outlook"})}
    assert set(mails) == {"Refund report", "Weekly newsletter"}  # the draft isn't read
    assert mails["Weekly newsletter"]["status"] == "skipped" or mails["Weekly newsletter"].get("is_work") is False or mails["Weekly newsletter"]["bulk"]
    t = db.tasks.find_one({"user_id": ids["e1"], "source": "outlook"})
    assert t and t["title"] == TASK_JSON["tasks"][0]["title"] and t["email_subject"] == "Refund report"
    evs = {e["title"]: e for e in db.calendar_events.find({"user_id": ids["e1"], "source": "outlook"})}
    assert set(evs) == {"Customer call", "Focus (free)"} and evs["Customer call"]["busy"] and not evs["Focus (free)"]["busy"]
    assert evs["Customer call"]["start_time"] == "10:30" and evs["Customer call"]["google_id"] == "ms:e1"
    # a second read only asks for newer mail and doesn't duplicate
    r = post(client, "/api/teams/sync", {}).json()
    assert r["emails"] == 0 and r["events"] == 2 and g.seen_filters[-1] != g.seen_filters[0]
    assert db.tasks.count_documents({"source": "outlook"}) == 1
    me = client.get("/api/chat/me").json()["teams"]
    assert set(me["features"]) == {"mail", "calendar"}
    # Google calendar sync leaves Outlook events alone
    from app import calsync
    db.gmail_accounts.insert_one({"_id": "ga", "user_id": ids["e1"], "email": "divya@gmail.com", "refresh_token": google.encrypt("x"), "scopes": [google.CALENDAR_SCOPE]})
    monkeypatch.setattr(google, "list_events", lambda tok, lo, hi: [])
    calsync.sync_calendar(ids["e1"], token="t")
    assert db.calendar_events.count_documents({"user_id": ids["e1"], "source": "outlook"}) == 2


# ---------------------------------------------------------------- Google Drive and Notion

def test_save_report_to_drive(client, org, fakes, monkeypatch):
    ids = people(client, org)
    as_(client, "T001", "Arjun1234")
    assert post(client, "/api/reports/drive", {"format": "sheet"}).status_code == 409  # Google not connected
    connect(client)
    assert "drive" in post(client, "/api/reports/drive", {"format": "sheet"}).json()["detail"].lower()  # connected before Drive was asked for
    get_db().gmail_accounts.update_one({"user_id": ids["tl"]}, {"$push": {"scopes": google.DRIVE_SCOPE}})
    uploads = []
    inner = google.transport

    def wrap(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/upload/drive/v3/files":
            ctype = req.headers["content-type"]
            boundary = ctype.split("boundary=")[1]
            parts = req.content.split(f"--{boundary}".encode())
            meta = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].strip())
            uploads.append((meta, parts[2][:200]))
            return httpx.Response(200, json={"id": "f1", "name": meta["name"], "webViewLink": "https://docs.google.com/spreadsheets/d/f1"})
        return inner.handle_request(req)
    monkeypatch.setattr(google, "transport", httpx.MockTransport(wrap))
    r = post(client, "/api/reports/drive", {"format": "sheet", "weeks": 4}).json()
    assert r["url"] == "https://docs.google.com/spreadsheets/d/f1"
    meta, data = uploads[0]
    assert meta["mimeType"] == "application/vnd.google-apps.spreadsheet" and meta["name"].startswith("CommitmentOS report")
    assert b"PK" in data  # the .xlsx bytes
    post(client, "/api/reports/drive", {"format": "pdf"})
    assert uploads[1][0]["name"].endswith(".pdf") and "mimeType" not in uploads[1][0] and b"%PDF" in uploads[1][1]


def test_send_report_and_project_to_notion(client, org, monkeypatch):
    ids = people(client, org)
    s = get_settings()
    as_(client, "T001", "Arjun1234")
    assert post(client, "/api/reports/notion", {}).status_code == 409
    monkeypatch.setattr(s, "notion_token", "ntn_test")
    monkeypatch.setattr(s, "notion_parent_page_id", "https://www.notion.so/Team-Reports-0123456789abcdef0123456789abcdef")
    pages = []

    def fake(req):
        assert req.headers["authorization"] == "Bearer ntn_test" and req.headers["notion-version"] == notion.VERSION
        if req.method == "GET":
            return httpx.Response(200, json={"object": "page"})
        b = json.loads(req.content)
        pages.append(b)
        return httpx.Response(200, json={"id": "p1", "url": "https://www.notion.so/p1"})
    monkeypatch.setattr(notion, "transport", httpx.MockTransport(fake))
    assert post(client, "/api/reports/notion", {"weeks": 4}).json()["url"] == "https://www.notion.so/p1"
    b = pages[0]
    assert b["parent"] == {"page_id": "0123456789abcdef0123456789abcdef"}
    kinds = [x["type"] for x in b["children"]]
    assert kinds[:3] == ["paragraph", "heading_2", "bulleted_list_item"] and "table" in kinds
    table = next(x for x in b["children"] if x["type"] == "table")["table"]
    assert table["table_width"] == 6 and len(table["children"]) == 5  # header + 4 weeks
    pid = post(client, "/api/projects", {"name": "Refunds", "member_ids": [ids["e1"]]}).json()["id"]
    post(client, f"/api/projects/{pid}/tasks", {"title": "API design", "assignee_id": ids["e1"]})
    assert post(client, f"/api/projects/{pid}/notion", {}).status_code == 200
    proj = pages[1]
    assert proj["properties"]["title"]["title"][0]["text"]["content"].startswith("Refunds (REFU) status")
    assert any(x["type"] == "table" and x["table"]["children"][1]["table_row"]["cells"][0][0]["text"]["content"] == "API design" for x in proj["children"])
    assert doctor.check_notion()["state"] == "ok"


def test_old_email_index_is_migrated_and_drive_scope_is_optional(monkeypatch):
    import mongomock
    from app import db as dbmod
    d = mongomock.MongoClient().get_database("migrate")
    d.emails.create_index([("user_id", 1), ("gmail_id", 1)], unique=True)  # as databases before Phase 16 have it
    d.emails.insert_one({"user_id": "u", "gmail_id": "g1"})
    dbmod._email_indexes(d)  # noqa: SLF001
    names = d.emails.index_information()
    assert "user_id_1_gmail_id_1" not in names and "user_gmail_id_unique" in names and "user_outlook_id_unique" in names
    d.emails.insert_many([{"user_id": "u", "outlook_id": "o1"}, {"user_id": "u", "outlook_id": "o2"}])  # no gmail_id: no clash now
    dbmod._email_indexes(d)  # noqa: SLF001  - running twice is harmless
    monkeypatch.setattr(get_settings(), "google_drive_enabled", True)
    scope = lambda: parse_qs(google.auth_url("s").split("?", 1)[1])["scope"][0].split()  # noqa: E731
    assert google.DRIVE_SCOPE in scope()
    monkeypatch.setattr(get_settings(), "google_drive_enabled", False)
    assert google.DRIVE_SCOPE not in scope()
