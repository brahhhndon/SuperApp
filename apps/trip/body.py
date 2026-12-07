"""A Notion page's body — the write-up under its properties — as text.

Each Place and Itinerary page carries one (Oct 18): "At a glance", "Friends'
notes", "What reviewers say", "How to book", "Links"; "Plan", "Booking details".
It is read **on request**, not on sync: 950 pages of blocks is a thousand more
requests a refresh, for prose most of which is never opened.

Kept once read, in the snapshot's own database, and read again only when
Notion's `last_edited_time` for the page has moved on — the sync already
records that, so an edit in Notion shows on the next tap after a refresh.

Rendered to a small Markdown: headings, paragraphs, lists, to-dos, quotes,
callouts, dividers and links. Anything else (a table, an embed, a file) is
counted and left out, and the count is reported, so the screen can say
"and 2 things the app does not show" rather than pretend the page is whole.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from apps.trip import db
from apps.trip.notion import Client, NotionError

MAX_DEPTH = 2            # toggles and callouts open one level; the write-ups are flat
TEXT_BLOCKS = ("paragraph", "heading_1", "heading_2", "heading_3", "bulleted_list_item",
               "numbered_list_item", "to_do", "quote", "callout", "toggle")


def _rich(parts: Optional[List[Dict[str, Any]]]) -> str:
    """Rich text as Markdown: bold, italic, code and links survive, the rest is text."""
    out = []
    for p in parts or []:
        text = p.get("plain_text") or ""
        if not text:
            continue
        marks = p.get("annotations") or {}
        if marks.get("code"):
            text = "`{}`".format(text)
        if marks.get("bold"):
            text = "**{}**".format(text)
        if marks.get("italic"):
            text = "_{}_".format(text)
        href = p.get("href")
        if href:
            text = "[{}]({})".format(text, href)
        out.append(text)
    return "".join(out)


def render(blocks: List[Dict[str, Any]], fetch_children=None, depth: int = 0) -> Tuple[List[str], int]:
    """(lines of Markdown, count of blocks left out)."""
    lines: List[str] = []
    skipped = 0
    number = 0
    for b in blocks:
        kind = b.get("type")
        body = b.get(kind) or {}
        text = _rich(body.get("rich_text"))
        indent = "  " * depth
        if kind == "numbered_list_item":
            number += 1
        else:
            number = 0
        if kind == "paragraph":
            lines.append(indent + text if text else "")
        elif kind in ("heading_1", "heading_2", "heading_3"):
            lines.append("{}{} {}".format(indent, "#" * int(kind[-1]), text))
        elif kind == "bulleted_list_item":
            lines.append("{}- {}".format(indent, text))
        elif kind == "numbered_list_item":
            lines.append("{}{}. {}".format(indent, number, text))
        elif kind == "to_do":
            lines.append("{}- [{}] {}".format(indent, "x" if body.get("checked") else " ", text))
        elif kind == "quote":
            lines.append("{}> {}".format(indent, text))
        elif kind == "callout":
            icon = (body.get("icon") or {}).get("emoji") or ""
            lines.append("{}> {}{}".format(indent, icon + " " if icon else "", text))
        elif kind == "toggle":
            lines.append("{}**{}**".format(indent, text))
        elif kind == "divider":
            lines.append("---")
        elif kind in ("bookmark", "link_preview", "embed"):
            url = body.get("url") or ""
            caption = _rich(body.get("caption")) or url
            lines.append("{}[{}]({})".format(indent, caption, url) if url else indent + caption)
        elif kind == "child_page":
            lines.append("{}**{}** (a page inside this one)".format(indent, body.get("title") or ""))
        else:
            skipped += 1
            continue
        if b.get("has_children") and fetch_children and depth + 1 < MAX_DEPTH and kind in TEXT_BLOCKS:
            inner, more = render(fetch_children(b["id"]), fetch_children, depth + 1)
            lines.extend(inner)
            skipped += more
        elif b.get("has_children") and kind in TEXT_BLOCKS:
            skipped += 1
    return lines, skipped


def _edited_in_snapshot(conn, page_id: str) -> Optional[str]:
    row = conn.execute("SELECT edited FROM pages WHERE id = ?", (page_id,)).fetchone()
    return row["edited"] if row else None


def get(page_id: str, client: Optional[Client] = None, force: bool = False,
        trip_id: Optional[str] = None) -> Dict[str, Any]:
    """The page's body, from the cache when Notion has not edited it since.
    With `trip_id`, only a page of that trip (a KeyError for any other)."""
    conn = db.connect()
    try:
        if conn.execute("SELECT 1 FROM pages WHERE id = ? AND (? IS NULL OR trip_id = ?)",
                        (page_id, trip_id, trip_id)).fetchone() is None:
            raise KeyError(page_id)
        edited = _edited_in_snapshot(conn, page_id)
        cached = conn.execute("SELECT markdown, skipped, edited, fetched_at FROM bodies WHERE page_id = ?",
                              (page_id,)).fetchone()
        if cached and not force and cached["edited"] == edited:
            return {"page_id": page_id, "markdown": cached["markdown"], "skipped": cached["skipped"],
                    "fetched_at": cached["fetched_at"], "cached": True}
        owned = client is None
        client = client or Client()
        try:
            blocks = client.block_children(page_id)
            lines, skipped = render(blocks, client.block_children)
        finally:
            if owned:
                client.close()
        markdown = "\n".join(lines).strip()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("INSERT INTO bodies (page_id, markdown, skipped, edited, fetched_at) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT(page_id) DO UPDATE SET markdown = excluded.markdown, skipped = excluded.skipped, "
                     "edited = excluded.edited, fetched_at = excluded.fetched_at",
                     (page_id, markdown, skipped, edited, now))
        conn.commit()
        return {"page_id": page_id, "markdown": markdown, "skipped": skipped, "fetched_at": now, "cached": False}
    finally:
        conn.close()


def tickets(stop_id: str, client: Optional[Client] = None, trip_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """The stop's Tickets files with URLs good for the next hour.

    Notion signs file URLs for about an hour, so the snapshot keeps only the
    count and the page is asked again when a ticket is actually wanted.
    """
    conn = db.connect()
    try:
        if conn.execute("SELECT 1 FROM pages WHERE source = 'itinerary' AND id = ? AND (? IS NULL OR trip_id = ?)",
                        (stop_id, trip_id, trip_id)).fetchone() is None:
            raise KeyError(stop_id)
    finally:
        conn.close()
    owned = client is None
    client = client or Client()
    try:
        page = client.page(stop_id)
    finally:
        if owned:
            client.close()
    prop = (page.get("properties") or {}).get("Tickets") or {}
    out = []
    for f in prop.get("files") or []:
        source = f.get(f.get("type") or "") or {}
        if source.get("url"):
            out.append({"name": f.get("name") or "Ticket", "url": source["url"], "expires": source.get("expiry_time")})
    return out
