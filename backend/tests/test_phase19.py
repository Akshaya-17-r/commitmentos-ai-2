"""Phase 19: weekly summary, draft reply, meeting notes, GitHub PR links, what-if, burnout, Outlook mail links."""
from datetime import date, datetime, timedelta, timezone

from app import ai
from app.db import get_db

from .conftest import H, post
from .test_phase10 import as_, people


def D(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def _ai_off(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no AI configured")
    monkeypatch.setattr(ai, "generate_json", boom)


def test_weekly_summary_counts_real_work_and_ai_only_rewords(client, org, monkeypatch):
    people(client, org)
    as_(client, "E001", "Divya1234")
    _ai_off(monkeypatch)
    post(client, "/api/tasks", {"title": "Late thing", "due_date": D(-2), "estimate_hours": 2})
    post(client, "/api/tasks", {"title": "Soon thing", "due_date": D(3), "estimate_hours": 2})
    done = post(client, "/api/tasks", {"title": "Finished", "due_date": D(1)}).json()
    assert client.patch(f"/api/tasks/{done['id']}", json={"status": "done"}, headers=H).status_code == 200
    r = client.get("/api/ai/weekly-summary?use_ai=true", headers=H).json()
    assert r["source"] == "rules"  # AI down: still a summary
    f = r["facts"]
    assert (f["done_7d"], f["on_time_7d"], f["open"], f["overdue"], f["due_next_7d"]) == (1, 1, 2, 1, 1)
    assert "Late thing" in r["tips"][0]
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"summary": "Nice week, Divya.", "tips": ["Do the late thing."]})
    r = client.get("/api/ai/weekly-summary?use_ai=true", headers=H).json()
    assert r["source"] == "ai" and r["summary"] == "Nice week, Divya." and r["facts"]["overdue"] == 1


def test_draft_reply_is_only_for_your_own_mail_and_never_sent(client, org, monkeypatch):
    ids = people(client, org)
    db = get_db()
    db.emails.insert_one({"_id": "m1", "user_id": ids["e1"], "source": "gmail", "gmail_id": "g1", "subject": "Deck for Friday",
                          "from_name": "Priya Client", "from_email": "priya@x.com", "received_at": datetime.now(timezone.utc),
                          "snippet": "Can you send the deck?", "status": "done", "summary": "Asks for the deck by Friday."})
    db.emails.insert_one({"_id": "m2", "user_id": ids["e1"], "source": "outlook", "outlook_id": "o1", "subject": "Hello",
                          "from_name": "Sam", "from_email": "sam@x.com", "received_at": datetime.now(timezone.utc),
                          "snippet": "hi", "status": "done", "web_link": "https://outlook.office.com/mail/x"})
    as_(client, "E002", "Ravi12345")
    assert post(client, "/api/emails/m1/draft-reply", {}).status_code == 404  # someone else's mail
    as_(client, "E001", "Divya1234")
    _ai_off(monkeypatch)
    r = post(client, "/api/emails/m1/draft-reply", {"points": "I'll send it Thursday."}).json()
    assert r["source"] == "template" and "Hi Priya" in r["text"] and "Thursday" in r["text"] and r["subject"] == "Re: Deck for Friday"
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"reply": "Hi Priya, sending it Thursday. Divya"})
    assert post(client, "/api/emails/m1/draft-reply", {"tone": "short"}).json()["source"] == "ai"
    assert db.email_drafts.count_documents({"user_id": ids["e1"]}) == 2
    # Outlook mail used to crash this list (no gmail_id); now it opens in Outlook
    items = {e["id"]: e for e in client.get("/api/emails?view=all", headers=H).json()["items"]}
    assert items["m2"]["open_url"] == "https://outlook.office.com/mail/x" and items["m2"]["gmail_url"] is None
    assert items["m1"]["open_url"].startswith("https://mail.google.com/")


def test_meeting_notes_suggest_without_saving_and_reject_bad_dates(client, org, monkeypatch):
    people(client, org)
    as_(client, "E001", "Divya1234")
    before = get_db().tasks.count_documents({})
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"items": [
        {"title": "Send the API spec", "priority": "high", "due_date": D(2)},
        {"title": "Book the room", "priority": "urgent", "due_date": "1999-01-01"},
        {"title": "  ", "priority": "low", "due_date": None}]})
    r = post(client, "/api/ai/meeting-notes", {"title": "Sprint sync", "notes": "We agreed Divya sends the API spec by Friday."}).json()
    assert r["source"] == "ai" and len(r["items"]) == 2
    assert r["items"][0] == {"title": "Send the API spec", "priority": "high", "due_date": D(2)}
    assert r["items"][1]["priority"] == "medium" and r["items"][1]["due_date"] is None  # past date dropped
    assert get_db().tasks.count_documents({}) == before  # nothing saved
    _ai_off(monkeypatch)
    r = post(client, "/api/ai/meeting-notes", {"notes": "Notes\n- Divya to review the PR\n- weather was nice\n- Action: update the README"}).json()
    assert r["source"] == "rules" and [i["title"] for i in r["items"]] == ["Divya to review the PR", "Action: update the README"]


def test_github_pr_link_is_checked(client, org):
    people(client, org)
    as_(client, "E001", "Divya1234")
    t = post(client, "/api/tasks", {"title": "Refund API"}).json()
    for bad in ("javascript:alert(1)", "https://evil.com/a/b/pull/1", "https://github.com/a/b/issues/1", "http://github.com/a/b/pull/1"):
        assert client.put(f"/api/tasks/{t['id']}/github-pr", json={"url": bad}, headers=H).status_code == 422, bad
    r = client.put(f"/api/tasks/{t['id']}/github-pr", json={"url": "https://github.com/Akshaya-17-r/commitmentos-ai-2/pull/17/"}, headers=H).json()
    assert r["github_pr"] == {"url": "https://github.com/Akshaya-17-r/commitmentos-ai-2/pull/17", "repo": "Akshaya-17-r/commitmentos-ai-2", "number": 17}
    as_(client, "E002", "Ravi12345")
    assert client.put(f"/api/tasks/{t['id']}/github-pr", json={"url": None}, headers=H).status_code == 404
    as_(client, "E001", "Divya1234")
    assert client.put(f"/api/tasks/{t['id']}/github-pr", json={"url": ""}, headers=H).json()["github_pr"] is None


def test_what_if_previews_without_moving_and_burnout_flags(client, org):
    ids = people(client, org)
    db = get_db()
    as_(client, "E001", "Divya1234")
    own = post(client, "/api/tasks", {"title": "Her own task", "due_date": D(4), "estimate_hours": 25}).json()
    for i in range(2):
        post(client, "/api/tasks", {"title": f"Other {i}", "due_date": D(4), "estimate_hours": 25})
    as_(client, "T001", "Arjun1234")
    big = post(client, "/api/delegation", {"assignee_id": ids["e1"], "title": "Big job", "due_date": D(5), "estimate_hours": 30}).json()
    big = big.get("task", big)
    assert post(client, "/api/planning/what-if", {"task_id": own["id"], "to_user_id": ids["e2"]}).status_code == 404  # not one they gave out
    as_(client, "E002", "Ravi12345")
    assert post(client, "/api/planning/what-if", {"task_id": big["id"], "to_user_id": ids["e1"]}).status_code == 403  # employees can't
    as_(client, "T001", "Arjun1234")
    assert post(client, "/api/planning/what-if", {"task_id": big["id"], "to_user_id": ids["other"]}).status_code == 400  # not their person
    r = post(client, "/api/planning/what-if", {"task_id": big["id"], "to_user_id": ids["e2"]}).json()
    assert r["task"]["hours"] == 30 and r["from"]["load_after"] < r["from"]["load_before"]
    assert r["to"]["load_after"] > (r["to"]["load_before"] or 0)
    assert db.tasks.find_one({"_id": big["id"]})["user_id"] == ids["e1"]  # nothing moved
    # Divya: 105 h of open work in a 10-day window -> flagged now
    rows = {x["id"]: x for x in client.get("/api/planning/team", headers=H).json()["items"]}
    assert rows[ids["e1"]]["burnout"]["flag"] is True and rows[ids["e2"]]["burnout"]["flag"] is False
    # Ravi: over capacity on most tracked days -> flagged from history
    for n in range(1, 8):
        db.load_snapshots.insert_one({"_id": f"{ids['e2']}:{n}", "user_id": ids["e2"], "date": D(-n), "load": 1.1 if n != 3 else 0.9})
    rows = {x["id"]: x for x in client.get("/api/planning/team", headers=H).json()["items"]}
    assert rows[ids["e2"]]["burnout"] == {"flag": True, "reason": "Over capacity on 6 of the last 7 tracked days."}
