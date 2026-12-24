"""Where each section's Notion database is, and how rows get there.

On 2026-10-19 Notion gained a **SuperApp** page organized the way the app is —
one child page per section, and under each the databases that section reads or
writes:

    SuperApp
    ├── Date Night   → Restaurants                       (source)
    │                  Planned nights                    (both ways)
    ├── Recipe Box   → Recipes, This Week, Pantry        (both ways)
    ├── NYC Today    → Saved events                      (snapshot)
    ├── Career       → Roles, Achievements, Talks,
    │                  Education, Exclusions             (source)
    └── Trip         → (the trip's own page holds its databases; `apps/trip/sync.py`)

*Source* means Notion holds the record and the app syncs from it, sending its
own edits there first — the trip's rule. *Both ways* (2026-10-25) means either
side may change a row and each field is decided against the last agreement
(`core/two_way.py`). *Snapshot* means the app holds the
record and writes a copy here for browsing and searching; edits in Notion are
overwritten.

**Databases are found by title under the SuperApp page**, not by ids pasted
into `.env`. The walk is: the SuperApp page's children → the child page whose
title is the section's → its children → the child database whose title
matches → that database's data source. The ids found are remembered in a small
JSON file so a sync costs no walking; a remembered id that stops answering
(403/404 — moved, rebuilt, unshared) is forgotten and looked up again, once.
Only the SuperApp page itself is configured (`NOTION_SUPERAPP_PAGE`, its id or
link). Without it the hub is not set up, exactly as without `NOTION_TOKEN`.

`upsert` is the one write pattern every snapshot and export uses: each local
row carries the app's own key in an **App id** column, Notion's rows are read
once and matched by it, and a row is created, updated or left alone. A key the
app has never seen stays where it is — callers decide what an orphan means.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from core import schedules as coreschedules
from core.notion import Client, NotionError, flatten, normalize_id

log = logging.getLogger("core.notion_hub")


SECTIONS = {
    "dining": "Date Night",
    "kitchen": "Recipe Box",
    "city": "NYC Today",
    "career": "Career",
    "trip": "Trip",
}

KEY = "App id"

_lock = threading.Lock()


def configured() -> bool:
    """Whether there is a token and a SuperApp page to look under. Nothing
    here touches the network."""
    return bool((os.environ.get("NOTION_TOKEN") or "").strip()) and bool(page_id())


def page_id() -> str:
    """The SuperApp page (`NOTION_SUPERAPP_PAGE`): an id, not a secret. The
    token decides what can be read; this only says where to look."""
    raw = (os.environ.get("NOTION_SUPERAPP_PAGE") or "").strip()
    return normalize_id(raw) if raw else ""


def cache_path() -> str:
    """Beside the schedules database: the one path every section already
    shares, `/data/schedules.db` in the container."""
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "notion-sources.json")


def _read_cache() -> Dict[str, str]:
    try:
        with open(cache_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
    except (OSError, ValueError):
        return {}


def _write_cache(data: Dict[str, str]) -> None:
    try:
        os.makedirs(os.path.dirname(cache_path()) or ".", exist_ok=True)
        with open(cache_path(), "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
    except OSError as exc:
        log.warning("notion hub: could not remember where the databases are: %s", exc)


def _plain(parts: Optional[List[Dict[str, Any]]]) -> str:
    return "".join(p.get("plain_text") or "" for p in (parts or [])).strip()


def _block_title(block: Dict[str, Any]) -> str:
    kind = block.get("type") or ""
    body = block.get(kind) or {}
    if kind == "child_page":
        return (body.get("title") or "").strip()
    if kind == "child_database":
        return (body.get("title") or "").strip()
    return ""


class Hub:
    """One client, the SuperApp page, and the ids it leads to."""

    def __init__(self, client: Optional[Client] = None):
        self._owned = client is None
        self.client = client or Client()

    def close(self) -> None:
        if self._owned:
            self.client.close()

    def __enter__(self) -> "Hub":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    # ── Finding ──────────────────────────────────────────────────────────────

    def _walk(self, section: str, title: str) -> str:
        section_title = SECTIONS.get(section, section)
        root = page_id()
        if not root:
            raise NotionError("NOTION_SUPERAPP_PAGE is not set, so there is no SuperApp page to look under.", 404)
        page = None
        for block in self.client.block_children(root):
            if block.get("type") == "child_page" and _block_title(block).casefold() == section_title.casefold():
                page = block["id"]
                break
        if not page:
            raise NotionError("The SuperApp page in Notion has no {!r} page under it (looked under {}). "
                              "Share the SuperApp page with the integration: ••• → Connections.".format(
                                  section_title, root), 404)
        database = None
        for block in self.client.block_children(page):
            if block.get("type") == "child_database" and _block_title(block).casefold() == title.casefold():
                database = block["id"]
                break
        if not database:
            raise NotionError("The {!r} page in Notion has no database titled {!r}.".format(section_title, title), 404)
        sources = self.client.database(database).get("data_sources") or []
        if not sources or not sources[0].get("id"):
            raise NotionError("The {!r} database has no data source — Notion returned none.".format(title), 404)
        return normalize_id(sources[0]["id"])

    def source(self, section: str, title: str) -> str:
        """The data source id for `title` under the section's page, remembered."""
        key = "{}/{}".format(section, title)
        with _lock:
            cache = _read_cache()
            if cache.get(key):
                return cache[key]
        found = self._walk(section, title)
        with _lock:
            cache = _read_cache()
            cache[key] = found
            _write_cache(cache)
        log.info("notion hub: %s is data source %s", key, found)
        return found

    def forget(self, section: str, title: str) -> None:
        key = "{}/{}".format(section, title)
        with _lock:
            cache = _read_cache()
            if cache.pop(key, None) is not None:
                _write_cache(cache)

    def with_source(self, section: str, title: str, fn: Callable[[Client, str], Any]) -> Any:
        """Run `fn(client, data_source_id)`, looking the id up again once if the
        remembered one no longer answers."""
        source = self.source(section, title)
        try:
            return fn(self.client, source)
        except NotionError as exc:
            if exc.status not in (403, 404):
                raise
            self.forget(section, title)
            fresh = self.source(section, title)
            if fresh == source:
                raise
            log.info("notion hub: %s/%s moved from %s to %s", section, title, source, fresh)
            return fn(self.client, fresh)

    def rows(self, section: str, title: str) -> List[Dict[str, Any]]:
        """Every row, flattened (`core.notion.flatten`)."""
        return self.with_source(section, title, lambda c, s: [flatten(p) for p in c.query(s)])


def require_key(flats: List[Dict[str, Any]], title: str, key: str = KEY) -> None:
    """Refuse a database whose key column is gone. Notion sends every column it
    has on every row, empty or not, so one row answers for all. Without it no
    row can be matched, and a sync would import every one of them again on
    every pass (review 2026-12-23, 2.24)."""
    if flats and key not in flats[0]["props"]:
        raise NotionError("The {} database in Notion has no {!r} column, so its rows can't be matched and nothing "
                          "was synced. Rename the column back to {!r}, or restore it.".format(title, key, key), 400)


# ── Dates both ways ──────────────────────────────────────────────────────────

def as_datetime(value: Any) -> Optional[datetime]:
    """A Notion date value (flattened dict or string) or a SQLite stamp
    ("2026-10-18 03:00:00", "2026-10-18T03:00:00Z", with or without an offset)
    as an aware UTC datetime. None when it is not a time."""
    if isinstance(value, dict):
        value = value.get("start")
    if not value or not isinstance(value, str):
        return None
    raw = value.strip().replace(" ", "T")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso_utc(value: Any) -> Optional[str]:
    """The same moment as Notion likes to receive it: `2026-10-18T03:00:00Z`."""
    parsed = as_datetime(value)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ") if parsed else None


def date_start(value: Any) -> str:
    """The date part of a flattened Notion date, or ''."""
    if isinstance(value, dict):
        value = value.get("start")
    return (value or "")[:10] if isinstance(value, str) else ""


# ── The write pattern ────────────────────────────────────────────────────────

def upsert(client: Client, source: str, items: Iterable[Tuple[Any, Any]],
           props_of: Callable[[Any], Dict[str, Any]],
           stale: Optional[Callable[[Any, Dict[str, Any]], bool]] = None,
           children_of: Optional[Callable[[Any], List[Dict[str, Any]]]] = None,
           key: str = KEY) -> Dict[str, Any]:
    """Bring Notion's rows in line with `items`, matched on the key column.

    `items` yields `(key_value, item)`. For each: no row with that key →
    created (with a body from `children_of`, when given); a row, and `stale`
    says it changed (or no `stale` given) → properties updated, and the body
    rewritten when `children_of` is given; otherwise left alone.

    Returns counts, `pages` (key → page id, for relations), and `orphans`: the
    rows Notion has whose key the caller did not mention.
    """
    existing: Dict[Any, Dict[str, Any]] = {}
    for page in client.query(source):
        flat = flatten(page)
        value = flat["props"].get(key)
        if value is None or value == "":
            continue
        existing[_norm_key(value)] = flat
    created = updated = unchanged = 0
    pages: Dict[Any, str] = {}
    seen = set()
    for key_value, item in items:
        k = _norm_key(key_value)
        seen.add(k)
        props = props_of(item)
        found = existing.get(k)
        if found is None:
            page = client.create_page(source, props, children_of(item) if children_of else None)
            pages[k] = page.get("id") or ""
            created += 1
            continue
        pages[k] = found["id"]
        if stale is not None and not stale(item, found):
            unchanged += 1
            continue
        client.update_page(found["id"], props)
        if children_of is not None:
            client.replace_children(found["id"], children_of(item))
        updated += 1
    orphans = [flat for k, flat in existing.items() if k not in seen]
    return {"created": created, "updated": updated, "unchanged": unchanged,
            "pages": pages, "orphans": orphans}


def _norm_key(value: Any) -> Any:
    """Numbers come back from Notion as floats; `7` and `7.0` are one key."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else value
    if isinstance(value, str):
        stripped = value.strip()
        try:
            number = float(stripped)
        except ValueError:
            return stripped
        return int(number) if number.is_integer() else number
    return value


def trash(client: Client, flats: Iterable[Dict[str, Any]]) -> int:
    """Send rows to Notion's trash (recoverable there). Returns how many."""
    count = 0
    for flat in flats:
        if flat.get("id"):
            client.update_page(flat["id"], in_trash=True)
            count += 1
    return count
