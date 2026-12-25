"""Finding the trips in Notion, and keeping the ones that matter in step with it.

**Notion is where trips live.** Its Travel Plans database has a row per trip (a name and a
date range); a trip you can plan in the app is a row whose page holds the guide's databases,
an Itinerary and its Places. `watch` reads that database, and for each row:

  * upserts its row in `trips` (the id is the Notion page id), never deleting one;
  * looks at the row's page for child databases titled Itinerary and Places, which is how
    a trip with a plan is told from an idea: the same by-title-under-the-page reading
    sync.py does for the guide's databases;
  * notes a row that is no longer there as `gone` (archived or deleted in Notion), so it
    stays in the history with its data, and clears that if it comes back;
  * syncs, with the existing per-trip sync, only the trips that matter now (trips.window:
    the current one, a pinned one, one in progress, one starting within 90 days), and at
    most every few hours: a trip that has ended is history, read once and left.

**Where Travel Plans is.** `TRIP_NOTION_TRIPS` names it. When that is blank (the normal
case) it is the database Mexico City's page lives in, so nothing needs setting, and it is
kept in `settings` so a later look costs no request.

**What it costs.** One query for the rows, then for a row it has not seen, or that Notion
says changed, or that has no databases yet: its page's children and each database's
data source (three or four requests). A quiet look at a few trips is a handful of requests
every thirty minutes, on the process's shared pace (core/notion.py `RATE`), so it cannot add
to a 429 for the other sections. One trip's failure is logged and counted; it never stops the
others.
"""

from __future__ import annotations

import json
import re
import logging
import os
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from apps.trip import config, db, scope, sync, trips
from apps.trip.notion import Client, NotionError, flatten, normalize_id, title_of

log = logging.getLogger("trip.discovery")

# The trips whose Private checkbox changed in Notion during one look (`_read_config` fills it, `watch` reads and
# empties it under its lock): Money's copy is told once the look has saved them.
_visibility_changed: List[str] = []

ENV = "TRIP_NOTION_TRIPS"
EVERY_MINUTES = 30
RESYNC_HOURS = 6                    # a trip in the window is read again after this long, or when Notion says it changed
KEPT_SOURCE = "trips_source"        # settings key: where Travel Plans was found last time

_lock = threading.Lock()
APP_WROTE_PREFIX = "trip_app_wrote:"   # settings key: when the app last saved its own change to a trip's row


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _precise() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def mark_app_write(conn: sqlite3.Connection, trip_id: str) -> None:
    """The app has just saved a change of its own to this trip (creation.update): a look that read Travel Plans
    before it must not put the older row back (review 2026-11-15, #6: a trip just made private, visible again
    for half an hour). The caller commits."""
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (APP_WROTE_PREFIX + trip_id, _precise()))


def _app_wrote_since(conn: sqlite3.Connection, trip_id: str, since: str) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (APP_WROTE_PREFIX + trip_id,)).fetchone()
    return bool(row and row["value"] >= since)


# ── Where Travel Plans is ────────────────────────────────────────────────────

def trips_source(client: Client, conn: sqlite3.Connection) -> str:
    """The Travel Plans data source: named in .env, else kept from last time, else the
    database Mexico City's page is in."""
    given = normalize_id(os.environ.get(ENV))
    if given:
        return given
    kept = conn.execute("SELECT value FROM settings WHERE key = ?", (KEPT_SOURCE,)).fetchone()
    if kept and normalize_id(kept["value"]):
        return normalize_id(kept["value"])
    parent = (client.page(scope.DEFAULT_TRIP_ID).get("parent") or {})
    found = normalize_id(parent.get("data_source_id"))
    if not found and parent.get("database_id"):
        sources = (client.database(normalize_id(parent["database_id"])).get("data_sources") or [])
        found = normalize_id(sources[0].get("id")) if sources else ""
    if not found:
        raise NotionError("Mexico City's page is not in a database, so the trips cannot be found: "
                          "set {} in .env to Travel Plans' database.".format(ENV))
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (KEPT_SOURCE, found))
    conn.commit()
    return found


# ── Reading a row ────────────────────────────────────────────────────────────

def _day(value: Any) -> Optional[str]:
    """A Notion date's day, YYYY-MM-DD, whether it carries a time or not."""
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _dates(props: Dict[str, Any]) -> Dict[str, Optional[str]]:
    span = props.get("Date")
    if not isinstance(span, dict):
        # Any date property will do: the column is the owner's to name.
        span = next((v for v in props.values() if isinstance(v, dict) and "start" in v), None) or {}
    start = _day(span.get("start"))
    end = _day(span.get("end")) or start
    if start and end and end < start:
        end = start
    return {"start": start, "end": end}


def databases_of(client: Client, page_id: str) -> Dict[str, Any]:
    """The child databases of a trip's page: `{itinerary, places, modules}`, the first two the
    data source ids (or ''), `modules` the titles of every database on the page."""
    found: Dict[str, str] = {"itinerary": "", "places": ""}
    titles: List[str] = []
    for block in client.block_children(page_id):
        if block.get("type") != "child_database":
            continue
        title = ((block.get("child_database") or {}).get("title") or "").strip()
        titles.append(title)
        key = title.casefold()
        if key in found and not found[key]:
            sources = client.database(block["id"]).get("data_sources") or []
            if sources:
                found[key] = normalize_id(sources[0].get("id"))
    return {"itinerary": found["itinerary"], "places": found["places"], "modules": titles}


def _building(before: sqlite3.Row) -> bool:
    """Whether the app's own setup of this trip is under way (running, or stopped and waiting for Retry)."""
    try:
        state = json.loads(before["setup"]) if before["setup"] else None
    except (TypeError, ValueError):
        return False
    return bool(state and state.get("state") in ("running", "failed") and state.get("by_app"))


def _upsert(conn: sqlite3.Connection, row: Dict[str, Any], name: str, span: Dict[str, Optional[str]],
            found: Optional[Dict[str, Any]]) -> str:
    """Write one trip's row; answers `new`, `changed` or `same`."""
    before = conn.execute("SELECT * FROM trips WHERE id = ?", (row["id"],)).fetchone()
    if found is not None and row["id"] != scope.DEFAULT_TRIP_ID:
        # A look at the page that finds no Itinerary or Places means there is none now (the owner deleted or moved it):
        # the old id is not kept, or every sync of it would fail, every thirty minutes, for good. Mexico City's
        # databases are named in .env, so a look that cannot find them (a lost permission) changes nothing there.
        itinerary, places = found.get("itinerary") or None, found.get("places") or None
        if before is not None and _building(before):
            # The app is making this trip's databases right now: a look that began before it wrote their ids and
            # ends after must not blank them (the look's answer is older than the setup).
            itinerary = itinerary or before["itinerary_ds"] or None
            places = places or before["places_ds"] or None
    else:
        itinerary = (found or {}).get("itinerary") or (before["itinerary_ds"] if before else None) or None
        places = (found or {}).get("places") or (before["places_ds"] if before else None) or None
    modules = json.dumps(found["modules"]) if found else (before["modules"] if before else None)
    # Mexico City's databases are named in .env, and it is a plan from the start; any other
    # trip is a plan once both its databases are known.
    kind = "planned" if (itinerary and places) or row["id"] == scope.DEFAULT_TRIP_ID else "idea"
    # A row with no Date (or one cleared in Notion) does not erase the dates the app already holds for the trip
    # (found in its plan): they would be found again, by building the plan, on every look.
    span = {"start": span["start"] or (before["start_date"] if before else None),
            "end": span["end"] or (before["end_date"] if before else None)}
    if before is None:
        conn.execute(
            "INSERT INTO trips (id, name, start_date, end_date, kind, itinerary_ds, places_ds, modules, url, "
            "row_edited, discovered_at, seen_at, watched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["id"], name, span["start"], span["end"], kind, itinerary, places, modules, row.get("url"),
             row.get("edited"), _now(), _now(), _now()))
        _read_config(conn, row)
        return "new"
    conn.execute(
        "UPDATE trips SET name = ?, start_date = ?, end_date = ?, kind = ?, itinerary_ds = ?, places_ds = ?, "
        "modules = ?, url = ?, row_edited = ?, seen_at = ?, gone_at = NULL, watched_at = ? WHERE id = ?",
        (name, span["start"], span["end"], kind, itinerary, places, modules, row.get("url"),
         row.get("edited"), _now(), _now() if found is not None else before["watched_at"], row["id"]))
    _read_config(conn, row)
    same = (before["name"], before["start_date"], before["end_date"], before["itinerary_ds"], before["places_ds"]) == \
        (name, span["start"], span["end"], itinerary, places)
    return "same" if same and not before["gone_at"] else "changed"


def _read_config(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    """A trip's settings from the columns Travel Plans carries (Where, Time zone, Home base, Currency):
    Notion is the record, so a value there replaces the app's copy. Only what the row says; a blank
    column changes nothing, and Mexico City (which has none, and whose settings are the defaults) is never touched."""
    if row["id"] == scope.DEFAULT_TRIP_ID:
        return
    found = trips.row_config(row.get("props") or {})
    warnings = []
    kept = conn.execute("SELECT timezone, currency, where_ FROM trips WHERE id = ?", (row["id"],)).fetchone()
    if found.get("timezone") and not config.zone_ok(found["timezone"]):
        # Say what the app does meanwhile: it keeps the zone it held, and only a trip that never had one reads as Mexico City's.
        uses = ("keeps using {}".format(kept["timezone"]) if kept and kept["timezone"] and config.zone_ok(kept["timezone"])
                else "reads as Mexico City's clock")
        warnings.append("The Time zone column says {!r}, which is not a time zone name (use one like Europe/Paris), "
                        "so this trip {} until it is fixed.".format(found.pop("timezone"), uses))
    if found.get("currency") and not config.currency_ok(found["currency"]):
        uses = ("keeps using {}".format(kept["currency"]) if kept and kept["currency"] and config.currency_ok(kept["currency"])
                else "reads as pesos")
        warnings.append("The Currency column says {!r}, which is not a currency code (use one like EUR), so prices "
                        "{} until it is fixed.".format(found.pop("currency"), uses.replace("reads as", "read as")))
    trips.set_warning(conn, row["id"], " ".join(warnings))
    if not found:
        return
    sets, args = [], []
    for column, key in (("where_", "where"), ("timezone", "timezone"), ("currency", "currency"),
                        ("language", "language")):
        if found.get(key):
            sets.append("{} = ?".format(column))
            args.append(found[key])
    if found.get("where") and kept and kept["where_"] and found["where"] != kept["where_"]:
        # Moved to another place in Notion: the city the app kept is the old one's (creation.update does the same).
        sets += ["city = ?", "local_city = NULL"]
        args.append(found["where"])
    # What a country says (country.py): a two-letter code and a units word the app knows; anything else is left out.
    if re.fullmatch(r"[A-Za-z]{2}", found.get("country") or ""):
        sets.append("country = ?")
        args.append(found["country"].upper())
    if (found.get("units") or "").lower() in ("metric", "imperial"):
        sets.append("units = ?")
        args.append(found["units"].lower())
    # The Private checkbox is Notion's record of who may see the trip: a change is made known to what keeps a
    # copy (Money's picker) once it is saved.
    if "private" in found:
        was = conn.execute("SELECT private FROM trips WHERE id = ?", (row["id"],)).fetchone()
        if was is not None and bool(was["private"]) != bool(found["private"]):
            _visibility_changed.append(row["id"])
        sets.append("private = ?")
        args.append(1 if found["private"] else 0)
    if found.get("home"):
        sets += ["home_lat = ?", "home_lon = ?", "home_label = COALESCE(?, home_label)"]
        args += [found["home"]["lat"], found["home"]["lon"], found["home"].get("label")]
    if sets:
        conn.execute("UPDATE trips SET {} WHERE id = ?".format(", ".join(sets)), args + [row["id"]])


def _wants_databases(before: Optional[sqlite3.Row], edited: Optional[str]) -> bool:
    """Whether the row's page needs looking at: new, edited since, or still without its databases."""
    if before is None:
        return True
    if not (before["itinerary_ds"] and before["places_ds"]):
        return True
    return before["row_edited"] != edited


# ── One look ─────────────────────────────────────────────────────────────────

def watch(client: Optional[Client] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """One look at Travel Plans: the trips found, those gone, those synced. Answers a summary
    `{ok, rows, new, changed, gone, synced, failed: [..], skipped?}`; `ok` is False only when
    Notion could not be read at all (a row's own failure is in `failed`)."""
    from apps.trip import creation      # here, not at the top: creation reads this module
    if not _lock.acquire(blocking=False):
        return {"ok": True, "skipped": "already looking"}
    owned = client is None
    out: Dict[str, Any] = {"ok": True, "rows": 0, "new": 0, "changed": 0, "gone": 0, "synced": 0, "failed": []}
    conn = db.connect()
    try:
        # The trips known before the look: only one of these can have gone from Notion by the end of it. A trip
        # made while the look was reading (creation.py) is not among them, so it is never marked gone for not
        # being in rows that were read before it was there.
        known_before = [r["id"] for r in conn.execute("SELECT id FROM trips WHERE gone_at IS NULL AND hidden_at IS NULL")]
        try:
            client = client or Client()
            source = trips_source(client, conn)
            read_at = _precise()
            rows = list(client.query(source))
        except NotionError as exc:
            log.warning("trip: could not read Travel Plans: %s", exc)
            return {**out, "ok": False, "error": str(exc)}
        out["rows"] = len(rows)
        seen: List[str] = []
        del _visibility_changed[:]
        for page in rows:
            flat = flatten(page)
            seen.append(flat["id"])
            try:
                before = conn.execute("SELECT * FROM trips WHERE id = ?", (flat["id"],)).fetchone()
                if before is not None and _app_wrote_since(conn, flat["id"], read_at):
                    # The app changed this trip after the rows were read: this copy is older than the app's, and
                    # the next look reads the row as Notion now holds it.
                    continue
                # A trip whose page the app is still making (creation.py) is left to it: half its
                # databases would read as a plan before the rest are there.
                building = before is not None and creation.setting_up(conn, flat["id"])
                found = databases_of(client, flat["id"]) if not building and _wants_databases(before, flat["edited"]) else None
                result = _upsert(conn, flat, title_of(page) or "Untitled trip", _dates(flat["props"]), found)
                conn.commit()
                if result in ("new", "changed"):
                    out[result] += 1
            except NotionError as exc:
                conn.rollback()
                out["failed"].append("{}: {}".format(flat["id"], exc))
                log.warning("trip: could not read the trip %s: %s", flat["id"], exc)
        # A row Notion no longer has is history, not nothing: marked, never deleted. An empty
        # answer is not believed (a lost permission reads as no rows at all, and would mark every
        # trip gone, the current one included, until the next look): nothing is marked.
        stamp = _now()
        if rows:
            for trip_id in known_before:
                if trip_id not in seen and not creation.setting_up(conn, trip_id):
                    conn.execute("UPDATE trips SET gone_at = ? WHERE id = ? AND gone_at IS NULL AND hidden_at IS NULL", (stamp, trip_id))
                    out["gone"] += 1
        else:
            log.warning("trip: Travel Plans answered with no trips; none is marked gone")
        conn.commit()
        if _visibility_changed:                    # Private ticked or cleared in Notion: Money's picker learns at once
            changed = list(_visibility_changed)
            del _visibility_changed[:]
            trips.notify_changed()
            from apps.trip import edits
            for trip_id in changed:                # and so does its calendar, trip in the window or not
                edits._follow(trip_id)
        out["synced"] = _sync_window(conn, client, today or date.today(), out["failed"])
        log.info("trip: %s trip(s) in Travel Plans, %s new, %s changed, %s gone, %s synced%s",
                 out["rows"], out["new"], out["changed"], out["gone"], out["synced"],
                 ", {} failed".format(len(out["failed"])) if out["failed"] else "")
        return out
    finally:
        if owned and client is not None:
            client.close()
        conn.close()
        _lock.release()


def _stale(row: sqlite3.Row, now: datetime) -> bool:
    """Whether a trip in the window should be read again: never read, edited since, or old."""
    if not row["last_synced_at"]:
        return True
    if row["row_edited"] and row["row_edited"] > row["last_synced_at"]:
        return True
    try:
        last = datetime.strptime(row["last_synced_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return now - last >= timedelta(hours=RESYNC_HOURS)


FAILING_AFTER = 3       # this many syncs of a trip in a row that failed, and it is left alone until RESYNC_HOURS have passed


def _failing(conn: sqlite3.Connection, trip_id: str, now: datetime) -> bool:
    """Whether a trip's last syncs all failed, the newest within RESYNC_HOURS: not tried again every thirty
    minutes (each failure is a row in `syncs` and a red job), only once that long has passed."""
    last = conn.execute("SELECT ok, started_at FROM syncs WHERE trip_id = ? ORDER BY id DESC LIMIT ?",
                        (trip_id, FAILING_AFTER)).fetchall()
    if len(last) < FAILING_AFTER or any(r["ok"] for r in last):
        return False
    try:
        newest = datetime.strptime(last[0]["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return False
    # An edit in Notion since the last failure may be the fix: the rest ends, as `_stale` ends it for a trip that
    # was not failing (a row edited after its last look is read again at once).
    edited = conn.execute("SELECT row_edited FROM trips WHERE id = ?", (trip_id,)).fetchone()
    if edited and edited["row_edited"] and edited["row_edited"] > last[0]["started_at"]:
        return False
    return now - newest < timedelta(hours=RESYNC_HOURS)


def _sync_window(conn: sqlite3.Connection, client: Client, today: date, failed: List[str]) -> int:
    """The existing per-trip sync, for each trip that matters now and is due. Counts those read."""
    done = 0
    now = datetime.now(timezone.utc)
    for trip_id in trips.window(today, conn):
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if row is None or not _stale(row, now):
            continue
        if _failing(conn, trip_id, now):
            continue
        try:
            sync.run(client, trip_id=trip_id)
        except Exception as exc:                    # noqa: BLE001 - one trip's failure never stops the others
            failed.append("sync {}: {}".format(trip_id, exc))
            log.warning("trip: could not sync %s: %s", trip_id, exc)
            continue
        conn.execute("UPDATE trips SET last_synced_at = ? WHERE id = ?", (_now(), trip_id))
        conn.commit()
        done += 1
    return done


def run_watch_job() -> str:
    """The scheduled half: red when Travel Plans could not be read or a trip's sync failed."""
    out = watch()
    if out.get("skipped"):
        return "already looking"
    if not out["ok"]:
        raise RuntimeError("could not read Travel Plans: {}".format(out.get("error") or "unknown"))
    if out["failed"]:
        raise RuntimeError("{} trip(s) failed: {}".format(len(out["failed"]), "; ".join(out["failed"])[:300]))
    return "{} trip(s), {} new, {} changed, {} gone, {} synced".format(
        out["rows"], out["new"], out["changed"], out["gone"], out["synced"])
