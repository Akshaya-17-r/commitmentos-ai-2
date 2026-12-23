"""Outgoing events for n8n (or any automation tool).

Each event is POSTed as JSON to N8N_WEBHOOK_URL with a signature header, so the receiver can
check it really came from this server:

    X-CommitmentOS-Event: notification.task_assigned
    X-CommitmentOS-Signature: sha256=<hex HMAC-SHA256 of the raw body, key = N8N_SECRET>

Sending happens in the background with 3 tries; the last 50 deliveries are kept for the
Integrations page. Nothing is sent when N8N_WEBHOOK_URL is empty.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone

import httpx

from .config import get_settings
from .db import get_db

log = logging.getLogger("commitmentos.events")
transport: httpx.BaseTransport | None = None  # tests replace this
sync_mode = False  # tests send right away instead of in a thread


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def emit(event: str, data: dict) -> None:
    s = get_settings()
    if not s.n8n_webhook_url:
        return
    payload = {"id": uuid.uuid4().hex, "event": event, "at": datetime.now(timezone.utc).isoformat(), "data": data}
    if sync_mode:
        _deliver(payload)
    else:
        threading.Thread(target=_deliver, args=(payload,), daemon=True, name="n8n-event").start()


def _deliver(payload: dict) -> None:
    s = get_settings()
    body = json.dumps(payload, default=str).encode()
    headers = {"Content-Type": "application/json", "X-CommitmentOS-Event": payload["event"]}
    if s.n8n_secret:
        headers["X-CommitmentOS-Signature"] = sign(body, s.n8n_secret)
    status, error = None, None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=10, transport=transport) as c:
                r = c.post(s.n8n_webhook_url, content=body, headers=headers)
            status = r.status_code
            if r.status_code < 300:
                error = None
                break
            error = f"HTTP {r.status_code}"
        except httpx.HTTPError as e:
            error = "n8n isn't reachable" if isinstance(e, httpx.ConnectError) else type(e).__name__
        if not sync_mode:
            time.sleep(2 * (attempt + 1))
    try:
        db = get_db()
        db.webhook_log.insert_one({"_id": payload["id"], "event": payload["event"], "at": datetime.now(timezone.utc), "status": status, "error": error})
        old = [d["_id"] for d in db.webhook_log.find({}, {"_id": 1}).sort("at", -1).skip(50)]
        if old:
            db.webhook_log.delete_many({"_id": {"$in": old}})
    except Exception:
        log.exception("Couldn't log webhook delivery")
