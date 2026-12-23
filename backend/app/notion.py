"""Phase 16: send reports and project status to Notion as new pages.

Uses a Notion internal integration (NOTION_TOKEN) and a parent page (NOTION_PARENT_PAGE_ID) that has been
shared with that integration. Pages are only ever created, never changed or deleted.
"""
from __future__ import annotations

import re

import httpx

from .config import get_settings

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
transport: httpx.BaseTransport | None = None


class NotionError(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.notion_token and s.notion_parent_page_id)


def _text(s: str) -> list[dict]:
    return [{"type": "text", "text": {"content": str(s)[:1900]}}]


def heading(s: str) -> dict:
    return {"object": "block", "type": "heading_2", "heading_2": {"rich_text": _text(s)}}


def para(s: str) -> dict:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": _text(s)}}


def bullet(s: str) -> dict:
    return {"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": _text(s)}}


def table(header: list[str], rows: list[list]) -> dict:
    cells = lambda r: {"object": "block", "type": "table_row", "table_row": {"cells": [_text("" if v is None else v) for v in r]}}  # noqa: E731
    return {"object": "block", "type": "table", "table": {"table_width": len(header), "has_column_header": True, "has_row_header": False,
                                                          "children": [cells(header)] + [cells(r) for r in rows[:98]]}}


def parent_id() -> str:
    """Accepts the page ID or the page's link (the 32-character ID at the end)."""
    raw = get_settings().notion_parent_page_id.strip()
    m = re.search(r"([0-9a-fA-F]{32})(?:\?|$)", raw.replace("-", ""))
    return m.group(1) if m else raw


def create_page(title: str, blocks: list[dict]) -> dict:
    s = get_settings()
    body = {"parent": {"page_id": parent_id()}, "properties": {"title": {"title": _text(title)}}, "children": blocks[:100]}
    with httpx.Client(timeout=20, transport=transport) as c:
        r = c.post(f"{API}/pages", json=body, headers={"Authorization": f"Bearer {s.notion_token}", "Notion-Version": VERSION})
    if r.status_code == 401:
        raise NotionError("Notion didn't accept NOTION_TOKEN.")
    if r.status_code == 404:
        raise NotionError("Notion can't see the parent page. Open it in Notion → ••• → Connections → add your integration.")
    if r.status_code >= 300:
        try:
            msg = r.json().get("message", "")[:200]
        except ValueError:
            msg = ""
        raise NotionError(f"Notion didn't create the page (HTTP {r.status_code}{': ' + msg if msg else ''}).")
    return {"id": r.json()["id"], "url": r.json().get("url")}
