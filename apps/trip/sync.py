"""Read the trip from Notion into the local snapshot.

Two data sources, named in `.env`: the trip's **Itinerary** (one row per stop)
and its **Places** (one row per candidate place, related to from the
itinerary). Four more — the guide's Trip days, Día de Muertos events, Crawls
and Crawl stops — are found beside the Itinerary by title (`GUIDE`). Both are read whole on every sync; Places is the large one — 875
rows at the time of writing, nine requests at a hundred a page — and a sync is
something a person presses, not a loop.

**Property names are this trip's, by name.** The Notion databases were built
by hand, so the columns are what they are. `EXPECTED` lists the ones the plan
reads; a sync that finds one missing still succeeds, and says which, because a
renamed column otherwise reads as every value in it being blank.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from apps.trip import db, scope, stay as stay_
from apps.trip.notion import Client, NotionError, flatten, normalize_id, title_of

log = logging.getLogger("trip.sync")

EXPECTED = {
    "itinerary": ("Stop", "Day", "Date", "Time", "Order", "Kind", "Place", "Address",
                  "Booking", "Confirmation", "Link", "Notes", "Optional",
                  "Reservation status", "Confirmation #", "Platform", "Party size",
                  "Cancel by", "Reconfirm by", "Cancellation policy"),
    "places": ("Name", "Type", "Zone", "Priority", "Status", "Hours", "How to book",
               "Reserve", "Categories", "Website", "Phone", "Booking link", "Google Maps"),
}

ENV = {"itinerary": "TRIP_NOTION_ITINERARY", "places": "TRIP_NOTION_PLACES"}

# The guide's databases, beside the Itinerary on the trip's page. Each is found
# by its title among the data sources shared with the integration, and kept
# only if its parent page is the Itinerary's — so another trip's "Crawls" is
# never read as this one's. An id in .env wins over the search.
GUIDE = {
    "days": ("TRIP_NOTION_DAYS", "Trip days"),
    "muertos": ("TRIP_NOTION_MUERTOS", "Día de Muertos events"),
    "crawls": ("TRIP_NOTION_CRAWLS", "Crawls"),
    "crawl_stops": ("TRIP_NOTION_CRAWL_STOPS", "Crawl stops"),
}


def configured() -> Dict[str, Any]:
    """What is set and what is missing, without touching the network.

    Mexico City's, from `.env`: the default trip. Another trip's databases are
    in its row (`ids_for`).
    """
    ids = {source: normalize_id(os.environ.get(name)) for source, name in ENV.items()}
    missing = []
    if not (os.environ.get("NOTION_TOKEN") or "").strip():
        missing.append("NOTION_TOKEN")
    missing.extend(ENV[s] for s, v in ids.items() if not v)
    return {"ok": not missing, "missing": missing, "ids": ids}


def ids_for(conn, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """`configured()`'s answer for one trip: Mexico City's from `.env`, any
    other's from its row in `trips` (where discovery or creation put them)."""
    trip = scope.resolve(trip_id)
    if trip == scope.DEFAULT_TRIP_ID:
        return configured()
    row = conn.execute("SELECT itinerary_ds, places_ds FROM trips WHERE id = ?", (trip,)).fetchone()
    ids = {"itinerary": normalize_id(row["itinerary_ds"]) if row else "",
           "places": normalize_id(row["places_ds"]) if row else ""}
    missing = []
    if not (os.environ.get("NOTION_TOKEN") or "").strip():
        missing.append("NOTION_TOKEN")
    if row is None:
        missing.append("a trips row for {}".format(trip))
    else:
        missing.extend("the trip's {} database".format(s) for s, v in ids.items() if not v)
    return {"ok": not missing, "missing": missing, "ids": ids}


def _parent_page(schema: Dict[str, Any]) -> Optional[str]:
    return normalize_id((schema.get("database_parent") or {}).get("page_id")) or None


def _title(schema: Dict[str, Any]) -> str:
    return "".join(t.get("plain_text") or "" for t in schema.get("title") or []).strip()


def find_guide(client: Client, trip_page: Optional[str], known: Optional[Dict[str, str]] = None,
               only: Optional[List[str]] = None, trip_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Where each guide database is: {source: {"id": …} or {"error": …}}.

    `known` is where each was found last time (kept in settings), so a refresh
    costs no searches; `only` limits a search to the sources named. The ids in
    `.env` are Mexico City's, so another trip's never reads them.
    """
    found: Dict[str, Dict[str, Any]] = {}
    for source, (env, title) in GUIDE.items():
        if only is not None and source not in only:
            continue
        # TRIP_NOTION_DAYS, _MUERTOS, _CRAWLS, _CRAWL_STOPS: Mexico City's only.
        given = normalize_id(os.environ.get(env)) if scope.resolve(trip_id) == scope.DEFAULT_TRIP_ID else ""
        if given:
            found[source] = {"id": given, "how": "env"}
            continue
        if known and known.get(source):
            found[source] = {"id": known[source], "how": "kept"}
            continue
        if not trip_page:
            found[source] = {"error": "the Itinerary's page is unknown, so {!r} cannot be found beside it".format(title)}
            continue
        try:
            candidates = client.search_data_sources(title)
        except NotionError as exc:
            found[source] = {"error": str(exc)}
            continue
        match = None
        for candidate in candidates:
            cid = normalize_id(candidate.get("id"))
            if not cid:
                continue
            # The search result may be partial, so the title and the parent
            # are read from the data source itself.
            try:
                schema = client.data_source(cid)
            except NotionError:
                continue
            if _title(schema).casefold() == title.casefold() and _parent_page(schema) == trip_page:
                match = cid
                break
        found[source] = {"id": match, "how": "search"} if match else {
            "error": "no database titled {!r} on the trip's page is shared with the integration".format(title)}
    return found


def _kept_guide(conn, trip_id: Optional[str] = None) -> Dict[str, str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?",
                       (scope.setting_key("guide_sources", trip_id),)).fetchone()
    try:
        return dict(json.loads(row["value"])) if row else {}
    except (TypeError, ValueError):
        return {}


def _keep_guide(conn, known: Dict[str, str], trip_id: Optional[str] = None) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (scope.setting_key("guide_sources", trip_id), json.dumps(known)))
    conn.commit()


def _missing_properties(schema: Dict[str, Any], source: str) -> List[str]:
    have = set((schema.get("properties") or {}).keys())
    label = source.capitalize()
    return ["{}.{}".format(label, name) for name in EXPECTED[source] if name not in have]


def _written_since(conn, source: str, trip: str, pages: List[Dict[str, Any]], began: str) -> Dict[str, Any]:
    """The snapshot's rows that are newer than this sync's read of them (review 2026-11-15): an edit or a new
    stop the app wrote straight to Notion while the sync was reading. Replacing them with the older read would
    take a just-added stop off the plan until the next sync. A row this read does not have is kept only when
    Notion stamped it after the read began (a stop made meanwhile); one deleted in Notion before that goes."""
    read = {p["id"]: p.get("edited") or "" for p in pages}
    out: Dict[str, Any] = {}
    for r in conn.execute("SELECT id, url, edited, props FROM pages WHERE source = ? AND trip_id = ?", (source, trip)):
        edited = r["edited"] or ""
        if not edited:
            continue
        if r["id"] in read:
            if read[r["id"]] and edited > read[r["id"]]:
                out[r["id"]] = r
        elif edited[:16] >= began:
            out[r["id"]] = r
    return out


def run(client: Optional[Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """One sync of one trip (Mexico City when none is named). Raises
    NotionError after recording it; returns a summary.

    A sync replaces **that trip's** rows and no one else's: every delete and
    every comparison is scoped by `trip_id`.
    """
    trip = scope.resolve(trip_id)
    conn = db.connect()
    setup = ids_for(conn, trip)
    if not setup["ok"]:
        conn.close()
        raise NotionError("Not configured: set {} in .env.".format(", ".join(setup["missing"])))

    sync_id = conn.execute("INSERT INTO syncs (trip_id) VALUES (?)", (trip,)).lastrowid
    conn.commit()
    # To the minute, as Notion's last_edited_time is: a page the app writes after this was read is kept below.
    began = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    owned = client is None
    client = client or Client()
    try:
        rows: Dict[str, List[Dict[str, Any]]] = {}
        missing: List[str] = []
        trip_name = ""
        stay: Optional[Dict[str, str]] = None
        trip_page: Optional[str] = None
        for source in ("itinerary", "places"):
            source_id = setup["ids"][source]
            schema = client.data_source(source_id)
            missing.extend(_missing_properties(schema, source))
            if source == "itinerary":
                parent = (schema.get("database_parent") or {}).get("page_id")
                trip_page = _parent_page(schema)
                if parent:
                    # The trip's own page — "Mexico City" — is where its name
                    # lives. A failure here costs the name, not the sync.
                    try:
                        trip_name = title_of(client.page(parent))
                    except NotionError as exc:
                        log.info("trip: could not read the trip page's title: %s", exc)
                    # And where we're staying, from the page's 🏠 callout
                    # (stay.py). A failure costs the Home card, not the sync.
                    try:
                        stay = stay_.from_blocks(client.block_children(parent))
                    except NotionError as exc:
                        log.info("trip: could not read the trip page's home callout: %s", exc)
            rows[source] = [flatten(page) for page in client.query(source_id)]

        # The guide: read what can be read, and say what could not. A missing
        # Crawls database costs the crawls, not the trip.
        guide: Dict[str, Dict[str, Any]] = {}
        known = _kept_guide(conn, trip)
        places = find_guide(client, trip_page, known, trip_id=trip)
        for source in list(places):
            where = places[source]
            for attempt in (1, 2):
                if "id" not in where:
                    guide[source] = {"error": where["error"]}
                    break
                try:
                    rows[source] = [flatten(page) for page in client.query(where["id"])]
                    guide[source] = {"rows": len(rows[source])}
                    known[source] = where["id"]
                    break
                except NotionError as exc:
                    # A database remembered from last time that no longer
                    # answers may have been moved or rebuilt: look again, once.
                    if attempt == 1 and where.get("how") == "kept" and exc.status in (403, 404):
                        known.pop(source, None)
                        where = find_guide(client, trip_page, None, only=[source], trip_id=trip)[source]
                        continue
                    guide[source] = {"error": str(exc)}
                    break
        _keep_guide(conn, known, trip)
        unread = [s for s, g in guide.items() if "error" in g]
        if unread:
            log.warning("trip: guide not read: %s", "; ".join("{}: {}".format(s, guide[s]["error"]) for s in unread))

        changes = _changes(conn, rows, trip)
        with conn:
            for source, pages in rows.items():
                kept = _written_since(conn, source, trip, pages, began)
                conn.execute("DELETE FROM pages WHERE source = ? AND trip_id = ?", (source, trip))
                conn.executemany(
                    "INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES (?, ?, ?, ?, ?, ?)",
                    [(source, p["id"], p["url"], p["edited"], json.dumps(p["props"], ensure_ascii=False), trip)
                     for p in pages if p["id"] not in kept],
                )
                conn.executemany(
                    "INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES (?, ?, ?, ?, ?, ?)",
                    [(source, r["id"], r["url"], r["edited"], r["props"], trip) for r in kept.values()])
            conn.execute(
                "UPDATE syncs SET finished_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), ok = 1, "
                "trip_name = ?, itinerary_rows = ?, place_rows = ?, missing_properties = ?, "
                "requests = ?, changes = ?, guide = ?, stay = ? WHERE id = ?",
                (trip_name, len(rows["itinerary"]), len(rows["places"]), json.dumps(missing),
                 client.requests, json.dumps(changes, ensure_ascii=False),
                 json.dumps(guide, ensure_ascii=False),
                 json.dumps(stay, ensure_ascii=False) if stay else None, sync_id),
            )
            # When this trip was last read, by whoever read it (the watch, the button, the digest): a read by
            # any of them counts, so the next is not a second full read of the same trip.
            conn.execute("UPDATE trips SET last_synced_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?", (trip,))
        log.info("trip: synced %s stops and %s places in %s requests%s",
                 len(rows["itinerary"]), len(rows["places"]), client.requests,
                 " — missing " + ", ".join(missing) if missing else "")
        _after_sync(conn, trip)
        return last(conn, trip)
    except Exception as exc:                        # noqa: BLE001 - any failure closes the row, then goes on up
        with conn:
            conn.execute(
                "UPDATE syncs SET finished_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), ok = 0, "
                "error = ?, requests = ? WHERE id = ?",
                (str(exc), client.requests, sync_id),
            )
        raise
    finally:
        if owned:
            client.close()
        conn.close()


def _changes(conn, rows: Dict[str, List[Dict[str, Any]]], trip_id: Optional[str] = None) -> Dict[str, Any]:
    """What this sync brings in, against the snapshot it replaces.

    By Notion's own `last_edited_time`, so an edit made a minute ago shows as
    a change even if the text happens to be the same. Every source, the
    guide's four included: the phone skips downloading the plan again when
    all of them are unchanged (2026-10-22), so a guide edit must count.
    """
    trip = scope.resolve(trip_id)
    out: Dict[str, Any] = {}
    names: List[str] = []
    for source, pages in rows.items():
        before = {r["id"]: r["edited"] for r in
                  conn.execute("SELECT id, edited FROM pages WHERE source = ? AND trip_id = ?",
                               (source, trip))}
        after = {p["id"]: p for p in pages}
        added = [i for i in after if i not in before]
        changed = [i for i in after if i in before and before[i] != after[i]["edited"]]
        removed = [i for i in before if i not in after]
        out[source] = {"added": len(added), "changed": len(changed), "removed": len(removed)}
        if source == "itinerary":
            names = [after[i]["props"].get("Stop") or "" for i in added + changed][:6]
    out["stops"] = [n for n in names if n]
    out["first"] = not any(conn.execute("SELECT 1 FROM syncs WHERE ok = 1 AND trip_id = ? LIMIT 1", (trip,)).fetchall())
    return out


def _after_sync(conn, trip_id: Optional[str] = None) -> None:
    """Whatever follows a good sync: today, the calendar, if it is switched on.

    Never fails the sync. A calendar that could not be written is reported on
    its own line; the trip itself was still read.
    """
    try:
        from apps.trip import calendar_sync

        calendar_sync.after_sync(trip_id)
    except Exception as exc:                        # noqa: BLE001
        log.warning("trip: calendar update after sync failed: %s", exc)


def _row(r) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    out = {k: r[k] for k in r.keys() if k != "trip_id"}      # the payload as it was before trips had an id
    out["ok"] = bool(out["ok"])
    out["missing_properties"] = json.loads(out["missing_properties"] or "[]")
    out["changes"] = json.loads(out.get("changes") or "null")
    out["guide"] = json.loads(out.get("guide") or "null")
    out["stay"] = json.loads(out.get("stay") or "null")
    return out


def last(conn=None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """The newest attempt, and the newest success — not always the same row.
    Of one trip's syncs (Mexico City's when none is named)."""
    own = conn is None
    conn = conn or db.connect()
    trip = scope.resolve(trip_id)
    try:
        attempt = conn.execute("SELECT * FROM syncs WHERE trip_id = ? ORDER BY id DESC LIMIT 1", (trip,)).fetchone()
        good = conn.execute("SELECT * FROM syncs WHERE ok = 1 AND trip_id = ? ORDER BY id DESC LIMIT 1",
                            (trip,)).fetchone()
        return {"last_attempt": _row(attempt), "last_success": _row(good)}
    finally:
        if own:
            conn.close()
