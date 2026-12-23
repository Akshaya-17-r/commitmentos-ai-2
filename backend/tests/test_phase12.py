"""Phase 12: Slack and Microsoft Teams. Slack, Microsoft and the AI are fakes; the Socket Mode test uses a real
local websocket server so the connect -> receive -> acknowledge -> handle path runs for real."""
import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from websockets.sync.server import serve

from app import ai, chatops, slack, teams
from app.config import get_settings
from app.db import get_db

from .conftest import H, post
from .test_phase10 import as_, people

T = date.today()
MON = T + timedelta(days=(7 - T.weekday()) % 7 or 7)
TASK_JSON = {"is_work": True, "category": "request", "summary": "Arjun needs the refund report.",
             "tasks": [{"title": "Send refund report to Arjun", "details": "", "kind": "task", "priority": "high",
                        "due_date": (MON + timedelta(days=1)).isoformat(), "due_time": None, "asked_by": "Arjun Mehta", "estimate_hours": 1}]}


class FakeSlack:
    """Answers slack.com/api calls and records what we sent (DMs, channel posts, response_url replies)."""

    def __init__(self, emails: dict[str, str]):
        self.by_email = emails  # email -> Slack user id
        self.by_id = {v: k for k, v in emails.items()}
        self.posts: list[dict] = []
        self.replies: list[dict] = []
        self.ws_url = ""

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "hooks.slack.com":
            self.replies.append(json.loads(req.content))
            return httpx.Response(200, text="ok")
        assert req.headers["authorization"].startswith("Bearer x")
        method = req.url.path.rsplit("/", 1)[-1]
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()} if req.headers.get("content-type", "").startswith("application/x-www") else {}
        body = json.loads(req.content) if req.headers.get("content-type", "").startswith("application/json") else {}
        if method == "users.lookupByEmail":
            sid = self.by_email.get(form["email"])
            return httpx.Response(200, json={"ok": True, "user": {"id": sid}} if sid else {"ok": False, "error": "users_not_found"})
        if method == "users.info":
            return httpx.Response(200, json={"ok": True, "user": {"id": form["user"], "profile": {"email": self.by_id.get(form["user"])}}})
        if method == "chat.postMessage":
            self.posts.append(body)
            return httpx.Response(200, json={"ok": True, "ts": "1.2"})
        if method == "chat.getPermalink":
            return httpx.Response(200, json={"ok": True, "permalink": "https://acme.slack.com/archives/C1/p1"})
        if method == "conversations.info":
            return httpx.Response(200, json={"ok": True, "channel": {"name": "payments"}})
        if method == "apps.connections.open":
            assert req.headers["authorization"] == "Bearer xapp-test"
            return httpx.Response(200, json={"ok": True, "url": self.ws_url})
        return httpx.Response(200, json={"ok": False, "error": "unknown_method"})


def gemini(reply_text: str = "You have 2 tasks due this week."):
    def h(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        if body.get("tools"):
            return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [{"text": reply_text}]}}]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(TASK_JSON)}]}}]})
    return httpx.MockTransport(h)


@pytest.fixture
def slack_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "slack_bot_token", "xoxb-test")
    monkeypatch.setattr(s, "slack_app_token", "xapp-test")
    monkeypatch.setattr(s, "slack_read_channels", "C1")
    monkeypatch.setattr(s, "slack_digest_channel", "CDIGEST")
    monkeypatch.setattr(slack, "sync_mode", True)
    fake = FakeSlack({"arjun@corp.example.com": "UARJUN", "divya@corp.example.com": "UDIVYA", "ravi@corp.example.com": "URAVI"})
    monkeypatch.setattr(slack, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(ai, "transport", gemini())
    return fake


def _emails(ids):
    db = get_db()
    for k, e in (("tl", "arjun"), ("e1", "divya"), ("e2", "ravi")):
        db.users.update_one({"_id": ids[k]}, {"$set": {"email": f"{e}@corp.example.com"}})


def test_leave_request_dm_with_buttons_and_approve_from_slack(client, org, slack_on):
    ids = people(client, org)
    _emails(ids)
    as_(client, "E001", "Divya1234")
    lv = post(client, "/api/leaves", {"type": "casual", "start_date": MON.isoformat(), "end_date": MON.isoformat(), "reason": "Doctor visit"}).json()
    dm = next(p for p in slack_on.posts if p["channel"] == "UARJUN")
    assert "asked for casual leave" in dm["text"]
    acts = [e["action_id"] for b in dm["blocks"] if b["type"] == "actions" for e in b["elements"]]
    assert f"cos_leave_approve:{lv['id']}" in acts and f"cos_leave_decline:{lv['id']}" in acts
    # Ravi presses Approve on Divya's leave: refused by the app's own rules
    slack.handle({"type": "interactive", "payload": {"type": "block_actions", "user": {"id": "URAVI"}, "response_url": "https://hooks.slack.com/a",
                                                   "actions": [{"action_id": f"cos_leave_approve:{lv['id']}"}]}})
    assert get_db().leaves.find_one({"_id": lv["id"]})["status"] == "pending" and "approve" not in slack_on.replies[-1]["text"].lower()[:9]
    # Arjun (her lead) presses it: approved, and Divya gets a DM
    slack.handle({"type": "interactive", "payload": {"type": "block_actions", "user": {"id": "UARJUN"}, "response_url": "https://hooks.slack.com/b",
                                                   "actions": [{"action_id": f"cos_leave_approve:{lv['id']}"}]}})
    assert get_db().leaves.find_one({"_id": lv["id"]})["status"] == "approved"
    assert slack_on.replies[-1]["text"].startswith("Approved: Divya Dev")
    assert any(p["channel"] == "UDIVYA" and "approved your casual leave" in p["text"] for p in slack_on.posts)


def test_people_can_turn_slack_off(client, org, slack_on):
    ids = people(client, org)
    _emails(ids)
    as_(client, "T001", "Arjun1234")
    me = client.get("/api/chat/me").json()
    assert me["slack"] == {"available": True, "found": True, "on": True, "commands": True}
    assert client.put("/api/chat/me/prefs", json={"slack": False}, headers=H).json()["slack"]["on"] is False
    as_(client, "E001", "Divya1234")
    n = len(slack_on.posts)
    assert post(client, "/api/leaves", {"type": "casual", "start_date": MON.isoformat(), "end_date": MON.isoformat(), "reason": "Personal work"}).status_code == 201
    assert len(slack_on.posts) == n  # Arjun turned Slack off: only the bell in the app


def test_channel_message_mentioning_people_becomes_their_tasks(client, org, slack_on):
    ids = people(client, org)
    _emails(ids)
    ev = {"type": "message", "channel": "C1", "user": "UARJUN", "ts": "1700000000.0001", "channel_type": "channel",
          "text": "<@UDIVYA> can you send me the refund report by Tuesday?"}
    slack.handle({"type": "events_api", "payload": {"event": ev}})
    t = get_db().tasks.find_one({"user_id": ids["e1"], "source": "slack"})
    assert t and t["title"] == "Send refund report to Arjun" and t["chat_where"] == "#payments" and t["chat_from"] == "Arjun Lead"
    assert t["chat_link"].startswith("https://acme.slack.com/") and t["estimate_hours"] == 1
    slack.handle({"type": "events_api", "payload": {"event": ev}})  # Slack retries: read once
    assert get_db().tasks.count_documents({"source": "slack"}) == 1
    slack.handle({"type": "events_api", "payload": {"event": {**ev, "channel": "C_OTHER", "ts": "2"}}})  # not a chosen channel
    slack.handle({"type": "events_api", "payload": {"event": {**ev, "ts": "3", "text": "lunch?"}}})  # mentions no one
    slack.handle({"type": "events_api", "payload": {"event": {**ev, "ts": "4", "bot_id": "B1"}}})  # bots are ignored
    assert get_db().tasks.count_documents({"source": "slack"}) == 1
    as_(client, "E001", "Divya1234")
    mine = [x for x in client.get("/api/tasks").json()["items"] if x["source"] == "slack"]
    assert mine and mine[0]["effort_hours"] == 1


def test_slash_command_and_dm_answer_as_that_person(client, org, slack_on):
    ids = people(client, org)
    _emails(ids)
    slack.handle({"type": "slash_commands", "payload": {"command": "/commitment", "text": "what's due this week?", "user_id": "UDIVYA",
                                                       "response_url": "https://hooks.slack.com/commands/1"}})
    assert slack_on.replies[-1]["text"] == "You have 2 tasks due this week." and slack_on.replies[-1]["response_type"] == "ephemeral"
    slack.handle({"type": "slash_commands", "payload": {"text": "hi", "user_id": "UNOBODY", "response_url": "https://hooks.slack.com/commands/2"}})
    assert "can't find you" in slack_on.replies[-1]["text"]
    slack.handle({"type": "slash_commands", "payload": {"text": "hi", "user_id": "UDIVYA", "response_url": "https://evil.example.com/x"}})
    assert slack_on.replies[-1]["text"] != "hi"  # replies only ever go to hooks.slack.com
    slack.handle({"type": "events_api", "payload": {"event": {"type": "message", "channel": "D1", "channel_type": "im", "user": "UDIVYA", "ts": "5", "text": "what's due?"}}})
    assert slack_on.posts[-1]["channel"] == "D1" and slack_on.posts[-1]["text"] == "You have 2 tasks due this week."


def test_assistant_proposal_confirmed_by_button(client, org, slack_on, monkeypatch):
    ids = people(client, org)
    _emails(ids)
    divya = get_db().users.find_one({"_id": ids["e1"]})
    from app.routers.assistant import _pending
    a = _pending(divya, "task", {"title": "Book flights", "due_date": None}, "Add the task “Book flights”")
    slack.handle({"type": "interactive", "payload": {"type": "block_actions", "user": {"id": "URAVI"}, "response_url": "https://hooks.slack.com/c",
                                                   "actions": [{"action_id": f"cos_confirm:{a['id']}"}]}})
    assert "already done" in slack_on.replies[-1]["text"]  # someone else's proposal
    slack.handle({"type": "interactive", "payload": {"type": "block_actions", "user": {"id": "UDIVYA"}, "response_url": "https://hooks.slack.com/c",
                                                   "actions": [{"action_id": f"cos_confirm:{a['id']}"}]}})
    assert slack_on.replies[-1]["text"] == "Task added." and get_db().tasks.find_one({"user_id": ids["e1"], "title": "Book flights"})


def test_digest_once_a_weekday_counts_not_titles(client, org, slack_on):
    ids = people(client, org)
    _emails(ids)
    now = datetime.now(timezone.utc)
    get_db().tasks.insert_one({"_id": "t1", "user_id": ids["e1"], "title": "Secret salary review", "status": "open", "due_date": (T - timedelta(days=1)).isoformat(),
                               "source": "manual", "created_at": now, "updated_at": now})
    loop = chatops.DigestLoop()
    monday = datetime.combine(MON, datetime.min.time()).replace(hour=9, minute=30)
    assert loop.run_once(monday.replace(hour=8)) == {"slack": False, "teams": False}  # before 09:15
    assert loop.run_once(monday)["slack"] is True and loop.run_once(monday)["slack"] is False  # once a day
    assert loop.run_once(monday + timedelta(days=5))["slack"] is False  # Saturday
    d = next(p for p in slack_on.posts if p["channel"] == "CDIGEST")
    txt = json.dumps(d)
    assert "1 overdue" in txt and "Secret salary review" not in txt


def test_socket_mode_connects_acks_and_handles(client, org, slack_on, monkeypatch):
    ids = people(client, org)
    _emails(ids)
    acks, got = [], threading.Event()

    def server(ws):
        ws.send(json.dumps({"type": "hello"}))
        ws.send(json.dumps({"type": "slash_commands", "envelope_id": "env-1", "payload": {"text": "what's due?", "user_id": "UDIVYA",
                                                                                        "response_url": "https://hooks.slack.com/s"}}))
        acks.append(json.loads(ws.recv(timeout=5)))
        got.set()
        time.sleep(0.5)

    with serve(server, "127.0.0.1", 0) as srv:
        port = srv.socket.getsockname()[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        slack_on.ws_url = f"ws://127.0.0.1:{port}/"
        loop = slack.SocketLoop()
        loop.start()
        assert got.wait(10)
        for _ in range(50):
            if slack_on.replies:
                break
            time.sleep(0.1)
        loop.stop()
        srv.shutdown()
    assert acks[0]["envelope_id"] == "env-1" and acks[0]["payload"]["text"] == "Thinking…"
    assert slack_on.replies[-1]["text"] == "You have 2 tasks due this week."
    assert slack.status["connected"] in (True, False) and slack.status["last_event_at"]


# ---------------------------------------------------------------- Teams

class FakeMicrosoft:
    def __init__(self):
        self.workflow: list[dict] = []
        self.refreshes = 0
        now = datetime.now(timezone.utc)
        self.msgs = [
            {"id": "m1", "messageType": "message", "createdDateTime": (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
             "from": {"user": {"id": "MS-ARJUN", "displayName": "Arjun Mehta"}},
             "body": {"contentType": "html", "content": "<p>Divya, please send me the <b>refund report</b> by Tuesday</p>"}},
            {"id": "m2", "messageType": "message", "createdDateTime": (now - timedelta(minutes=4)).isoformat().replace("+00:00", "Z"),
             "from": {"user": {"id": "MS-DIVYA", "displayName": "Divya Dev"}}, "body": {"contentType": "text", "content": "Sure"}},
            {"id": "m3", "messageType": "systemEventMessage", "createdDateTime": (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z"),
             "from": None, "body": {"content": ""}},
        ]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        u = req.url
        if u.host == "flow.example.com":
            self.workflow.append(json.loads(req.content))
            return httpx.Response(202)
        if u.host == "login.microsoftonline.com":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            assert form["client_secret"] == "ms-secret"
            if form["grant_type"] == "authorization_code":
                assert form["code"] == "good-code"
                return httpx.Response(200, json={"access_token": "at1", "refresh_token": "rt1"})
            self.refreshes += 1
            return httpx.Response(200, json={"access_token": "at2", "refresh_token": f"rt{self.refreshes + 1}"})
        assert u.host == "graph.microsoft.com" and req.headers["authorization"].startswith("Bearer at")
        if u.path == "/v1.0/me":
            return httpx.Response(200, json={"id": "MS-DIVYA", "mail": "divya@corp.example.com"})
        if u.path == "/v1.0/me/chats":
            return httpx.Response(200, json={"value": [
                {"id": "chat1", "topic": None, "chatType": "oneOnOne", "webUrl": "https://teams.microsoft.com/l/chat/1",
                 "lastMessagePreview": {"createdDateTime": self.msgs[1]["createdDateTime"]}},
                {"id": "old", "chatType": "group", "lastMessagePreview": {"createdDateTime": "2020-01-01T00:00:00Z"}}]})
        if u.path == "/v1.0/chats/chat1/messages":
            return httpx.Response(200, json={"value": self.msgs})
        return httpx.Response(404)


@pytest.fixture
def teams_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "teams_workflow_url", "https://flow.example.com/hook")
    monkeypatch.setattr(s, "ms_client_id", "ms-client")
    monkeypatch.setattr(s, "ms_client_secret", "ms-secret")
    monkeypatch.setattr(s, "ms_features", "chat")  # Phase 12 covers chats; Outlook is tested in Phase 16
    monkeypatch.setattr(teams, "sync_mode", True)
    fake = FakeMicrosoft()
    monkeypatch.setattr(teams, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(ai, "transport", gemini())
    return fake


def test_teams_messages_go_through_the_workflow(client, org, teams_on):
    ids = people(client, org)
    _emails(ids)
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/leaves", {"type": "casual", "start_date": MON.isoformat(), "end_date": MON.isoformat(), "reason": "Personal work"}).status_code == 201
    p = teams_on.workflow[-1]
    assert p["kind"] == "dm" and p["recipient"] == "arjun@corp.example.com"
    card = p["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard" and "asked for casual leave" in card["body"][0]["text"]
    assert card["actions"][0]["url"].startswith("http://localhost:5173/")
    as_(client, "HR001", "Strong123")
    assert "teams" in post(client, "/api/chat/digest", {}).json()
    assert teams_on.workflow[-1]["kind"] == "digest" and teams_on.workflow[-1]["recipient"] is None


def test_teams_sign_in_and_chats_become_tasks(client, org, teams_on):
    ids = people(client, org)
    _emails(ids)
    as_(client, "E001", "Divya1234")
    url = post(client, "/api/teams/connect", {}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == ["offline_access User.Read Chat.Read"] and q["redirect_uri"] == ["http://localhost:5173/api/teams/callback"]
    assert client.get("/api/teams/callback?state=wrong&code=good-code", follow_redirects=False).headers["location"].startswith("/profile?teams=error")
    r = client.get(f"/api/teams/callback?state={q['state'][0]}&code=good-code", follow_redirects=False)
    assert r.headers["location"] == "/profile?teams=connected"
    acct = get_db().teams_accounts.find_one({"_id": ids["e1"]})
    assert acct["ms_user_id"] == "MS-DIVYA" and acct["refresh_token"] != "rt1"  # stored encrypted
    # the first sync runs right after sign-in: Arjun's message becomes a task; Divya's own reply and the system message don't
    assert get_db().chat_messages.count_documents({"user_id": ids["e1"], "source": "teams"}) == 1
    t = get_db().tasks.find_one({"user_id": ids["e1"], "source": "teams"})
    assert t and t["chat_from"] == "Arjun Mehta" and t["chat_link"] == "https://teams.microsoft.com/l/chat/1"
    assert post(client, "/api/teams/sync", {}).json()["messages"] == 0  # nothing new since the last sync
    assert teams.decrypt(get_db().teams_accounts.find_one({"_id": ids["e1"]})["refresh_token"]).startswith("rt")  # rotated, still encrypted
    me = client.get("/api/chat/me").json()["teams"]
    assert me["connected"] and me["account"] == "divya@corp.example.com"
    assert post(client, "/api/teams/disconnect", {}).json()["ok"] and not get_db().teams_accounts.find_one({"_id": ids["e1"]})


def test_integrations_status_and_hr_test(client, org, slack_on, teams_on):
    ids = people(client, org)
    _emails(ids)
    as_(client, "HR001", "Strong123")
    st = client.get("/api/integrations/status").json()
    assert st["slack"]["configured"] and st["slack"]["socket"] and st["slack"]["read_channels"] == ["C1"]
    assert st["teams"]["webhook"] and st["teams"]["graph"]
    r = post(client, "/api/chat/test", {}).json()
    assert r["teams"].startswith("sent") and r["slack"].startswith("not sent")  # HR001's email isn't in the fake Slack
    as_(client, "E001", "Divya1234")
    assert post(client, "/api/chat/test", {}).status_code == 403
