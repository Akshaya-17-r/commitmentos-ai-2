"""MongoDB connection and indexes."""
from __future__ import annotations

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from .config import get_settings

_client: MongoClient | None = None
_db: Database | None = None


def connect(client: MongoClient | None = None) -> Database:
    """Open the connection once. Tests pass in a mongomock client."""
    global _client, _db
    s = get_settings()
    _client = client or MongoClient(s.mongodb_uri, serverSelectionTimeoutMS=8000, tz_aware=True)
    _db = _client[s.mongodb_db]
    ensure_indexes(_db)
    return _db


def get_db() -> Database:
    if _db is None:
        return connect()
    return _db


def ensure_indexes(db: Database) -> None:
    users = db.users
    users.create_index([("employee_id", ASCENDING)], unique=True)
    users.create_index([("email", ASCENDING)], unique=True)
    # Phone is optional, so only index documents that have one.
    users.create_index([("phone", ASCENDING)], unique=True, partialFilterExpression={"phone": {"$type": "string"}})
    users.create_index([("role", ASCENDING)])
    users.create_index([("team_lead_id", ASCENDING)])
    users.create_index([("manager_id", ASCENDING)])
    db.audit_log.create_index([("at", DESCENDING)])
    # Phase 2
    db.gmail_accounts.create_index([("user_id", ASCENDING)], unique=True)
    db.oauth_states.create_index([("state", ASCENDING)], unique=True)
    _email_indexes(db)
    db.emails.create_index([("user_id", ASCENDING), ("received_at", DESCENDING)])
    db.tasks.create_index([("user_id", ASCENDING), ("status", ASCENDING), ("due_date", ASCENDING)])
    # Phase 3
    db.calendar_events.create_index([("user_id", ASCENDING), ("start_date", ASCENDING)])
    db.leaves.create_index([("user_id", ASCENDING), ("start_date", ASCENDING)])
    db.leaves.create_index([("status", ASCENDING), ("approver_id", ASCENDING)])
    db.holidays.create_index([("date", ASCENDING)], unique=True)
    # Phase 4
    db.imports.create_index([("created_at", DESCENDING)])
    # Phase 5
    db.tasks.create_index([("assigned_by", ASCENDING), ("status", ASCENDING)])
    db.notifications.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    db.notifications.create_index([("user_id", ASCENDING), ("key", ASCENDING)])
    # Phase 6
    db.meetings.create_index([("attendees.user_id", ASCENDING), ("start_utc", ASCENDING)])
    # Phase 7
    db.jira_issues.create_index([("key", ASCENDING)], unique=True)
    db.jira_issues.create_index([("user_id", ASCENDING), ("sprint.state", ASCENDING)])
    db.jira_people.create_index([("account_id", ASCENDING)], unique=True)
    db.tasks.create_index([("source", ASCENDING), ("jira_key", ASCENDING)])
    db.webhook_log.create_index([("at", DESCENDING)])
    # Phase 10
    db.projects.create_index([("owner_id", ASCENDING)])
    db.projects.create_index([("member_ids", ASCENDING)])
    db.milestones.create_index([("project_id", ASCENDING), ("due_date", ASCENDING)])
    db.tasks.create_index([("project_id", ASCENDING)])
    db.handovers.create_index([("approver_id", ASCENDING), ("status", ASCENDING)])
    db.handovers.create_index([("from_id", ASCENDING)])
    db.handovers.create_index([("leave_id", ASCENDING)])
    db.users.create_index([("slack_id", ASCENDING)])
    db.time_entries.create_index([("user_id", ASCENDING), ("date", ASCENDING)])
    db.time_entries.create_index([("task_id", ASCENDING)])
    db.time_entries.create_index([("project_id", ASCENDING)])
    db.timesheets.create_index([("user_id", ASCENDING), ("week", ASCENDING)])
    db.timesheets.create_index([("status", ASCENDING), ("week", ASCENDING)])
    db.load_snapshots.create_index([("date", ASCENDING)])
    db.sessions.create_index([("user_id", ASCENDING), ("revoked_at", ASCENDING)])
    db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=7 * 86400)  # old sessions are cleaned up a week after expiry
    db.login_failures.create_index([("ip", ASCENDING), ("at", ASCENDING)])
    db.login_failures.create_index([("at", ASCENDING)], expireAfterSeconds=3600)
    db.twofa_challenges.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
    db.load_snapshots.create_index([("user_id", ASCENDING), ("date", ASCENDING)])
    db.chat_messages.create_index([("user_id", ASCENDING), ("at", ASCENDING)])
    # Phase 8
    db.assistant_actions.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])


def ping() -> bool:
    try:
        get_db().command("ping")
        return True
    except Exception:
        return False



def _email_indexes(db: Database) -> None:
    """Gmail and (Phase 16) Outlook mail share one collection: each ID is unique only among its own kind.
    Databases from before Phase 16 have a plain unique (user_id, gmail_id) index; it is replaced once."""
    from pymongo.errors import OperationFailure
    for name, info in db.emails.index_information().items():
        if info.get("key") == [("user_id", 1), ("gmail_id", 1)] and "partialFilterExpression" not in info:
            db.emails.drop_index(name)
    for field in ("gmail_id", "outlook_id"):
        try:
            db.emails.create_index([("user_id", ASCENDING), (field, ASCENDING)], unique=True, name=f"user_{field}_unique",
                                   partialFilterExpression={field: {"$exists": True}})
        except OperationFailure:
            pass  # already there
