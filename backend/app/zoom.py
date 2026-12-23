"""Phase 16: Zoom meeting links for meetings scheduled in the app.

Uses a Zoom Server-to-Server OAuth app (Account ID, Client ID, Client Secret in backend/.env): the app gets a
short-lived token from zoom.us and creates the meeting under ZOOM_HOST (an email of a Zoom user in your
account, default "me" = the app owner). Nothing is hosted; no public URL is needed.
"""
from __future__ import annotations

import time
from datetime import datetime

import httpx

from .config import get_settings

transport: httpx.BaseTransport | None = None
_token: dict = {"value": None, "until": 0.0}


class ZoomError(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.zoom_account_id and s.zoom_client_id and s.zoom_client_secret)


def _client() -> httpx.Client:
    return httpx.Client(timeout=15, transport=transport)


def token() -> str:
    if _token["value"] and time.time() < _token["until"]:
        return _token["value"]
    s = get_settings()
    with _client() as c:
        r = c.post("https://zoom.us/oauth/token", params={"grant_type": "account_credentials", "account_id": s.zoom_account_id},
                   auth=(s.zoom_client_id, s.zoom_client_secret))
    if r.status_code != 200:
        reason = (r.json().get("reason") or r.json().get("error")) if r.headers.get("content-type", "").startswith("application/json") else r.status_code
        raise ZoomError(f"Zoom didn't accept the app credentials ({reason}). Check ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID and ZOOM_CLIENT_SECRET.")
    out = r.json()
    _token.update(value=out["access_token"], until=time.time() + int(out.get("expires_in", 3600)) - 60)
    return out["access_token"]


def create_meeting(topic: str, start_local: datetime, minutes: int, agenda: str = "") -> dict:
    s = get_settings()
    body = {"topic": topic[:200], "type": 2, "start_time": start_local.replace(tzinfo=None).isoformat(timespec="seconds"), "timezone": s.timezone,
            "duration": minutes, "agenda": agenda[:2000], "settings": {"join_before_host": False, "waiting_room": True}}
    with _client() as c:
        r = c.post(f"https://api.zoom.us/v2/users/{s.zoom_host or 'me'}/meetings", json=body, headers={"Authorization": f"Bearer {token()}"})
    if r.status_code == 404:
        raise ZoomError(f"Zoom doesn't know the host {s.zoom_host or 'me'}. Set ZOOM_HOST to the email of a Zoom user in your account.")
    if r.status_code >= 300:
        raise ZoomError(f"Zoom couldn't create the meeting (HTTP {r.status_code}). The app needs the meeting:write:meeting:admin scope.")
    m = r.json()
    return {"id": m["id"], "join_url": m["join_url"], "password": m.get("password")}


def delete_meeting(meeting_id: int | str) -> None:
    with _client() as c:
        r = c.delete(f"https://api.zoom.us/v2/meetings/{meeting_id}", headers={"Authorization": f"Bearer {token()}"})
    if r.status_code not in (204, 404):
        raise ZoomError(f"Zoom couldn't cancel the meeting (HTTP {r.status_code}).")
