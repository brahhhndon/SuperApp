"""The events you starred in NYC Today, copied into Notion.

A saved event is the one thing in city a person made: a star on a listing that
will have expired by the time anyone looks for it again. `saved_events.db` is
backed up nightly; this writes the same rows into the **Saved events** database
under *NYC Today* on the SuperApp page, so the list is in Notion too — beside
the trip, the restaurants, the plans — and searchable there.

A snapshot, not a source: the app writes, Notion shows. A row's `Event key` is
the app's key; a saved event never changes once saved, so a row that exists is
left alone, a star taken back sends its row to Notion's trash, and a nightly
run against an unchanged list costs one query.

Top-level module like `backups`, because `city.py` reaches its neighbors that
way (`PYTHONPATH` names `apps/city`), and copied into the image by name in the
Dockerfile the way city's other files are.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from core import notion_hub
from core.notion import p_date, p_text, p_title, p_url

log = logging.getLogger("city.notion")

SECTION = "city"
TITLE = "Saved events"
COLUMNS = ("event_key", "event_date", "title", "venue", "address", "url", "source", "category",
           "price", "time", "saved_at")


def rows() -> List[Dict[str, Any]]:
    """The owner's saved events, oldest first; one row per key.

    The Notion page is his, so the partner's saved events never go there: the
    same rule the saved screens follow (`access_gate.saved_scope`)."""
    import city                       # top-level, the way backups.py explains

    conn = city._saved_conn()
    if conn is None:
        return []
    try:
        out: Dict[str, Dict[str, Any]] = {}
        scope, args = city.access_gate.saved_scope("owner")
        for raw in conn.execute("SELECT {} FROM saved_events WHERE 1{} ORDER BY saved_at".format(
                ", ".join(COLUMNS), scope), args):
            row = dict(zip(COLUMNS, raw))
            out.setdefault(row["event_key"], row)
        return list(out.values())
    finally:
        conn.close()


def props_of(row: Dict[str, Any]) -> Dict[str, Any]:
    saved = row.get("saved_at")
    try:
        saved_iso = datetime.fromtimestamp(float(saved), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError):
        saved_iso = None
    return {
        "Title": p_title(row.get("title")),
        "Date": p_date((row.get("event_date") or "")[:10] or None),
        "Time": p_text(row.get("time")),
        "Venue": p_text(row.get("venue")),
        "Address": p_text(row.get("address")),
        "Category": p_text(row.get("category")),
        "Price": p_text(row.get("price")),
        "Source": p_text(row.get("source")),
        "Link": p_url(row.get("url")),
        "Saved": p_date(saved_iso),
        "Event key": p_text(row.get("event_key")),
    }


def snapshot(hub: notion_hub.Hub) -> Dict[str, Any]:
    saved = rows()

    def run(client, source):
        result = notion_hub.upsert(
            client, source, ((r["event_key"], r) for r in saved), props_of=props_of,
            stale=lambda _row, _found: False, key="Event key")
        result["removed"] = notion_hub.trash(client, result["orphans"])
        return result

    return hub.with_source(SECTION, TITLE, run)


def describe(result: Dict[str, Any]) -> str:
    return "Saved events → Notion: {} added, {} removed, {} unchanged".format(
        result["created"], result.get("removed", 0), result["unchanged"])


def run_snapshot_job() -> str:
    """The scheduled half. Raises when Notion refused, so the run is red."""
    if not notion_hub.configured():
        return "Notion is not set up (NOTION_TOKEN, NOTION_SUPERAPP_PAGE), so there is nothing to write to"
    with notion_hub.Hub() as hub:
        result = snapshot(hub)
    log.info("city: %s", describe(result))
    return describe(result)


def enabled() -> bool:
    raw = (os.environ.get("CITY_NOTION_SNAPSHOT_ENABLED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on") if raw else True
