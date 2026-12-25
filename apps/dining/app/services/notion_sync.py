"""Date Night's restaurants, with Notion as the record.

Until 2026-10-19 the restaurant list lived only in `tracker.db`, edited through
the app's forms. It now also lives in the **Restaurants** database under *Date
Night* on the SuperApp page, and that copy is the source — the trip's rule,
applied here: **an edit made in the app goes to Notion first**, and the hourly
sync brings Notion's rows back. So a tip typed in Notion on the phone, a star
toggled on the card, a restaurant added in either place: one list.

Who owns which column:

  * **A person's fields** — name, neighborhood, cuisine, price, Michelin,
    difficulty, platform, the drop (type, days out, hour, minute), open days,
    speed tier and note, the booking link and whether a person verified it, the
    tip, the star, the flag note — Notion wins. The app writes its own edit to
    Notion as it is made (`after_change`), so Notion is never behind the app
    except while it is unreachable, and then the next sync brings Notion's
    value back: the edit is lost and said so in the log, never silently kept
    as a second version.
  * **The app's fields** — `Link status` and `Link checked` from the nightly
    link check, `Prime speed tier` from its scans, `Days out measured` from
    Measure on Resy — the app wins, and writes them to Notion for the record.
  * **`App id`** is the app's key. A Notion row without one is a restaurant
    added in Notion: it is created here and the id written back. A row whose
    id matches nothing here is treated the same way (the SuperApp page says
    so), unless that id was deleted in the app (`services/removals.py`): then
    its page is trashed, once, also when the delete's own write had failed.
    A second page with the same id (Notion's Duplicate copies it) is a new
    restaurant; one whose row was lost here comes back under its own id.

**A restaurant deleted in Notion stays in the app**, with its nights, scans and
history, and Needs-you says so: delete it here, or restore its page. The pass
remembers which App ids have had a page (`two_way.Base`), so it is not exported
again. Most of the list going missing at once is a lost table, not a person:
those rows are sent again, and said.

Edits and the pass take turns (`_turn`). An edit's write reads the row when it is
sent, not when it was made, so two quick taps can't land in the wrong order, and
the pass never pulls over a row whose write is still waiting.

The first sync against an empty Notion database is the export: every local
restaurant becomes a row. Idempotent throughout — a run interrupted halfway
matches what it already wrote on the next.

Nothing here contacts a reservation platform. The boundary in SPEC §6 holds:
this is the app's own list, moving between two places the person edits it.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core import attribution, notion_hub, sync_notes, two_way
from core.notion import (NotionError, flatten, p_checkbox, p_date, p_multi, p_number, p_select, p_text,
                         p_title, p_url)

from app.models import (DIFFICULTY_NAMES, DROP_TYPES, MEAL_NAMES, PLATFORM_NAMES, PLATFORMS, Restaurant,
                        meals_to_column, now_stamp, web_url)

from app.services import removals

log = logging.getLogger("dining.notion")

SECTION = "dining"
TITLE = "Restaurants"

DROP_NAMES = {"rolling": "Rolling", "monthly_1": "Monthly on the 1st", "monthly_15": "Monthly on the 15th",
              "none": "None"}
STARS = {"*": "★", "**": "★★", "***": "★★★"}
DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")

# Columns a person owns, in the model's names. `Restaurant.id`, the timestamps
# and the app's own columns are deliberately not here.
HUMAN = ("name", "neighborhood", "borough", "cuisine", "price_tier", "michelin", "difficulty", "platform",
         "drop_type", "days_out", "drop_hour", "drop_minute", "open_days", "meals", "speed_tier",
         "speed_note", "booking_url", "link_verified", "tip", "starred", "flag_note", "closed", "open_dates")

# Each in Notion's name, for `columns_of`.
COLUMN = {
    "name": "Name", "neighborhood": "Neighborhood", "borough": "Borough", "cuisine": "Cuisine",
    "price_tier": "Price", "michelin": "Michelin", "difficulty": "Difficulty", "platform": "Platform",
    "drop_type": "Drop type", "days_out": "Days out", "drop_hour": "Drop hour", "drop_minute": "Drop minute",
    "open_days": "Open days", "meals": "Meals", "speed_tier": "Speed tier", "speed_note": "Speed note",
    "booking_url": "Booking link", "link_verified": "Link verified", "tip": "Tip", "starred": "Starred",
    "flag_note": "Flag note", "closed": "Closed", "open_dates": "Open dates",
}

# The research jobs' columns (see "Restaurant research rules" in Notion):
# read from Notion and shown, never written by the app. Not in props_of, so an
# edit made in the app can never put back an older Sources over a job's new one.
RESEARCH = ("sources", "researched_on")

# The app's own columns: written to Notion, never read back from it.
APP_OWNED = ("Link status", "Link checked", "Prime speed tier", "Last live check", "Platform venue id",
             "Days out measured")

# Write-backs from a request run on a thread so a star tap does not wait on
# Notion; tests set this to True to see the result in the same call.
inline = False


def columns_of(names: Iterable[str]) -> List[str]:
    """The Notion columns an edit of these model fields sends (`after_change`'s
    `fields`): theirs, and the app's own, which say nothing of a person's."""
    return [COLUMN[n] for n in names if n in COLUMN] + list(APP_OWNED)


def _reverse(names: Dict[str, str]) -> Dict[str, str]:
    return {v.casefold(): k for k, v in names.items()}


_DIFFICULTY_OF = _reverse(DIFFICULTY_NAMES)
_PLATFORM_OF = _reverse(PLATFORM_NAMES)
_DROP_OF = _reverse(DROP_NAMES)
_STAR_OF = {v: k for k, v in STARS.items()}


def _open_days_names(column: Optional[str]) -> List[str]:
    if not column:
        return []
    try:
        days = json.loads(column)
    except (TypeError, ValueError):
        return []
    return [DAYS[int(d)] for d in days if isinstance(d, (int, float)) and 0 <= int(d) < 7]


def _open_days_column(names: Optional[List[str]]) -> Optional[str]:
    ints = sorted({DAYS.index(n) for n in (names or []) if n in DAYS})
    return json.dumps(ints) if ints else None


def _meal_names(r: Restaurant) -> List[str]:
    return [MEAL_NAMES[m] for m in (r.meals_list or []) if m in MEAL_NAMES]


def measured_on(r: Restaurant) -> Optional[str]:
    """The day Measure on Resy read the Days out this row has now, or None:
    once Days out is changed by anything else, it is no longer measured."""
    if r.measured_at is None or r.days_out is None or r.measured_days_out != r.days_out:
        return None
    return r.measured_at.date().isoformat()


def props_of(r: Restaurant) -> Dict[str, Any]:
    """Every column, as Notion takes it."""
    checked = r.link_checked_at
    if checked is not None:
        # Stored as New York wall clock (now_local), naive: an instant in UTC
        # for Notion, not the same digits marked "Z" (four or five hours early).
        if checked.tzinfo is None:
            from app.services.booking_window import app_tz

            checked = checked.replace(tzinfo=app_tz())
        checked = checked.astimezone(timezone.utc)
    return {
        "Name": p_title(r.name),
        "Neighborhood": p_text(r.neighborhood),
        "Borough": p_select(r.borough),
        "Cuisine": p_text(r.cuisine),
        "Price": p_select(r.price_tier),
        "Michelin": p_select(STARS.get(r.michelin or "", r.michelin or "")),
        "Difficulty": p_select(DIFFICULTY_NAMES.get(r.difficulty or "")),
        "Platform": p_select(PLATFORM_NAMES.get(r.platform or "")),
        "Drop type": p_select(DROP_NAMES.get(r.drop_type or "")),
        "Days out": p_number(r.days_out),
        "Drop hour": p_number(r.drop_hour),
        "Drop minute": p_number(r.drop_minute),
        "Open days": p_multi(_open_days_names(r.open_days)),
        "Meals": p_multi(_meal_names(r)),
        "Speed tier": p_number(r.speed_tier),
        "Speed note": p_text(r.speed_note),
        "Prime speed tier": p_number(r.prime_speed_tier),
        "Booking link": p_url(r.booking_url),
        "Link verified": p_checkbox(r.link_verified),
        "Tip": p_text(r.tip),
        "Starred": p_checkbox(r.starred),
        "Closed": p_checkbox(r.closed),
        "Open dates": p_text(r.open_dates),
        "Flag note": p_text(r.flag_note),
        "Link status": p_text(r.link_status),
        "Link checked": p_date(checked.strftime("%Y-%m-%dT%H:%M:%SZ") if checked else None),
        "Last live check": p_text(r.last_live_check),
        "Platform venue id": p_text(r.platform_venue_id),
        "Days out measured": p_date(measured_on(r)),
        "App id": p_number(r.id),
    }


def _int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def local_of(flat: Dict[str, Any]) -> Dict[str, Any]:
    """A person's fields from a Notion row, in the model's names and values."""
    p = flat["props"]
    out = _local_of(p)
    # A drop hour outside 0-23 (or minute outside 0-59) typed into Notion would
    # crash every window computation for the place (booking_window builds a
    # datetime from it): the row keeps the app's value and the sync says so.
    for key, top in (("drop_hour", 23), ("drop_minute", 59)):
        value = out.get(key)
        if value is not None and not 0 <= value <= top:
            log.warning("notion sync: %s %r on %r is out of range; kept the app's value",
                        key, value, out.get("name"))
            out.pop(key)
    # A Booking link that is not an http(s) address (a javascript: value) is
    # never stored: the row keeps the app's link.
    if out.get("booking_url") and web_url(out["booking_url"]) is None:
        log.warning("notion sync: Booking link on %r is not an http(s) address; kept the app's",
                    out.get("name"))
        out.pop("booking_url")
    return out


def _local_of(p: Dict[str, Any]) -> Dict[str, Any]:
    michelin = (p.get("Michelin") or "").strip()
    difficulty = (p.get("Difficulty") or "").strip().casefold()
    platform = (p.get("Platform") or "").strip().casefold()
    drop = (p.get("Drop type") or "").strip().casefold()
    return {
        "name": (p.get("Name") or "").strip(),
        "neighborhood": (p.get("Neighborhood") or "") or None,
        "borough": (p.get("Borough") or "") or None,
        "cuisine": (p.get("Cuisine") or "") or None,
        "price_tier": (p.get("Price") or "") or None,
        "michelin": _STAR_OF.get(michelin, michelin) or None,
        "difficulty": _DIFFICULTY_OF.get(difficulty),
        "platform": _PLATFORM_OF.get(platform) if _PLATFORM_OF.get(platform) in PLATFORMS else None,
        "drop_type": _DROP_OF.get(drop) if _DROP_OF.get(drop) in DROP_TYPES else None,
        "days_out": _int(p.get("Days out")),
        "drop_hour": _int(p.get("Drop hour")),
        "drop_minute": _int(p.get("Drop minute")) or 0,
        "open_days": _open_days_column(p.get("Open days")),
        "meals": meals_to_column(p.get("Meals") or []),
        "speed_tier": _int(p.get("Speed tier")),
        "speed_note": (p.get("Speed note") or "") or None,
        "booking_url": (p.get("Booking link") or "") or None,
        "link_verified": bool(p.get("Link verified")),
        "tip": (p.get("Tip") or "") or None,
        "starred": bool(p.get("Starred")),
        "closed": bool(p.get("Closed")),
        "open_dates": (p.get("Open dates") or "") or None,
        "flag_note": (p.get("Flag note") or "") or None,
        "sources": (p.get("Sources") or "") or None,
        "researched_on": notion_hub.date_start(p.get("Last researched")) or None,
    }


def _same(a: Any, b: Any) -> bool:
    """Empty and missing are one value. A text column here holds '' or NULL
    depending on which form wrote it, and Notion hands an empty property back
    as ''; counting that as a change pulled eleven untouched rows on the first
    real sync and rewrote them as NULL."""
    if isinstance(a, str) and not a:
        a = None
    if isinstance(b, str) and not b:
        b = None
    return a == b


def _apply(r: Restaurant, values: Dict[str, Any]) -> int:
    changed = 0
    for name in HUMAN + RESEARCH:
        if name in values and not _same(getattr(r, name), values[name]):
            setattr(r, name, values[name])
            changed += 1
    return changed


def _app_fields_differ(r: Restaurant, flat: Dict[str, Any]) -> bool:
    p = flat["props"]
    if (p.get("Link status") or "") != (r.link_status or ""):
        return True
    if _int(p.get("Prime speed tier")) != r.prime_speed_tier:
        return True
    if not _same(p.get("Last live check"), r.last_live_check) or not _same(p.get("Platform venue id"), r.platform_venue_id):
        return True
    if ((p.get("Days out measured") or {}).get("start") or "")[:10] != (measured_on(r) or ""):
        return True
    # To the minute: a Notion date keeps no seconds, so 18:41:44 comes back
    # as 18:41:00 and comparing seconds rewrote that row every hour.
    have = (notion_hub.iso_utc(p.get("Link checked")) or "")[:16]
    want = props_of(r)["Link checked"]["date"]
    return have != (want["start"][:16] if want else "")


def _settle(db: Session) -> None:
    """Commit what the pass has written so far, before its next Notion call.
    Each first sight or later edit of a page writes its attribution, and a pull
    writes the row; left open, that write transaction held SQLite's lock across
    every later row's Notion call (about three a second) until the pass's one
    commit at the end, longer than a request's 5 s busy wait, so her star or a
    Check now result in that window failed with "database is locked" (second
    review of 2026-11-20, L5; Kitchen's `_settle`, the same fix). A pass that
    fails part way keeps the rows it finished; the next pass finds them
    agreeing with Notion. The session does not expire on commit
    (`SessionLocal`), so the rows the pass loaded stay its snapshot."""
    db.commit()


# One at a time: the hourly pass, and each edit's own write. Without it a star's write could land
# between the pass's read and its pull, and a new place could be given a page by both.
_turn = threading.RLock()

# App id → writes made here and not sent yet. Notion's copy of those rows is the older one.
_unsent: Dict[int, int] = {}
_unsent_lock = threading.Lock()


def _waiting(app_id: int, by: int) -> None:
    with _unsent_lock:
        left = _unsent.get(app_id, 0) + by
        if left > 0:
            _unsent[app_id] = left
        else:
            _unsent.pop(app_id, None)


def sync(db: Session, hub: notion_hub.Hub) -> Dict[str, Any]:
    """One pass, both ways. Returns counts."""
    counts = {"pulled": 0, "imported": 0, "exported": 0, "written": 0, "unchanged": 0}

    def run(client, source):
        # Notion is read first and the rows after, and the pass then takes as
        # long as its per-row Notion calls do. An app edit committed after
        # this moment is newer than the snapshot, so its row is not pulled
        # this pass: Notion's older value would set the edit back, and keep
        # it back for an hour, or for good if the edit's own write to Notion
        # had failed (review of 2026-11-20, L6). The next pass pulls it.
        started = now_stamp()
        pages = list(client.query(source, archived=True))
        flats = [flatten(page) for page in pages]
        notion_hub.require_key(flats, TITLE)
        locals_ = {r.id: r for r in db.scalars(select(Restaurant)).all()}
        deleted = removals.deleted_ids(db)
        base = two_way.Base(SECTION, "restaurants")
        base.agreed_with(source)
        owner = two_way.originals((_int(f["props"].get("App id")), f["id"]) for f in flats)
        had = [k for k in base.keys() if int(k) in locals_]
        lost = [k for k in had if int(k) not in owner]
        put_back = {k for k in base.being_put_back() if int(k) in locals_}
        if two_way.wholesale(len(lost), len(had)):
            put_back.update(lost)
            sync_notes.note("dining:putback:restaurants", "dining",
                            "{} restaurants went missing from Notion at once and were put back".format(len(lost)),
                            "That looks like a restored or emptied database, not a deletion. To remove restaurants, "
                            "delete them in the app.", "/dining", level="today")
        base.put_back(put_back)
        seen = set()
        # Who made each page and who last edited it, as Notion says (read only).
        bot = attribution.bot_id(client)

        def fresh_id() -> int:
            """Above every id either side knows, so no page still to be read carries it."""
            return max([db.scalar(select(func.max(Restaurant.id))) or 0, *owner, *deleted,
                        *(int(k) for k in base.keys())]) + 1

        def had_page(app_id: int, page_id: Optional[str]) -> None:
            base.set(str(app_id), {"page": page_id})
            seen.add(app_id)

        for page, flat in zip(pages, flats):
            app_id = _int(flat["props"].get("App id"))
            copy = app_id is not None and owner[app_id] != flat["id"]
            r = locals_.get(app_id) if app_id is not None and not copy else None
            if flat["archived"]:
                # Put away in Notion, not deleted: neither side is changed.
                if r is not None:
                    had_page(r.id, flat["id"])
                    counts["unchanged"] += 1
                continue
            values = local_of(flat)
            record = deleted.get(app_id) if r is None and not copy else None
            if record is not None and not removals.gone_before(record, started):
                # Deleted in the app: its page goes too, and is not imported.
                # Trashed already since this pass read it, by the delete's own
                # write: nothing to do. (A page restored later is a new row.)
                if record.page_gone_at is None and removals.is_that_page(record, values["name"]):
                    client.update_page(flat["id"], in_trash=True)
                    removals.page_gone(db, app_id)
                    _settle(db)
                    counts["trashed"] = counts.get("trashed", 0) + 1
                    continue
                if record.page_gone_at is not None:
                    continue
            if r is None:
                if not values["name"]:
                    log.warning("dining: a Notion restaurant row has no name; left alone (%s)", flat["url"])
                    continue
                if app_id is not None and not copy and db.get(Restaurant, app_id) is not None:
                    continue                    # added here since the pass read the rows
                # The page's own id when it is free: a place lost here (an older backup) comes back
                # as itself, and no other page can be carrying it. Otherwise one nobody has had.
                own = app_id is not None and not copy and app_id > 0 and app_id not in deleted
                r = Restaurant(id=app_id if own else fresh_id(), **values)
                db.add(r)
                _settle(db)                     # the row's id is the App id Notion is given
                if not own:
                    try:
                        client.update_page(flat["id"], {"App id": p_number(r.id)})
                    except Exception:
                        # Its page still has no App id, so the next pass imports it again:
                        # this copy would be a second one.
                        db.delete(r)
                        _settle(db)
                        raise
                locals_[r.id] = r
                had_page(r.id, flat["id"])
                attribution.note(db, attribution.observe, "restaurant", r.id, page, bot, client=client)
                _settle(db)
                counts["imported"] += 1
                continue
            had_page(r.id, flat["id"])
            attribution.note(db, attribution.observe, "restaurant", r.id, page, bot, client=client)
            _settle(db)
            # Read now, not from the copy loaded above: an edit may land later.
            edited = db.scalar(select(Restaurant.updated_at).where(Restaurant.id == r.id))
            # An edit made before the pass, whose own write is waiting for it to end, is newer too.
            current = (edited is None or edited <= started) and r.id not in _unsent
            pulled = current and _apply(r, values) > 0
            # The copy loaded above may be older than that edit, so it is not
            # sent either; the edit's own write and the next pass carry it.
            written = current and _app_fields_differ(r, flat)
            if pulled:
                counts["pulled"] += 1
                _settle(db)                     # before this row's Notion call, not after the pass's last
            if written:
                full = props_of(r)
                client.update_page(flat["id"], {k: full[k] for k in APP_OWNED})
                counts["written"] += 1
            if not (pulled or written):
                counts["unchanged"] += 1
        for r in locals_.values():
            if r.id in seen:
                continue
            if db.scalar(select(Restaurant.id).where(Restaurant.id == r.id)) is None:
                continue                        # deleted in the app while this pass ran
            if base.get(str(r.id)) is not None and str(r.id) not in put_back:
                # Deleted in Notion: see the module's docstring.
                sync_notes.note("dining:gone:{}".format(r.id), "dining", "{} was deleted in Notion".format(r.name),
                                "It is still in Date Night, with its nights and history. Delete it there, or restore "
                                "the page from Notion's trash.", "/dining")
                continue
            made = client.create_page(source, props_of(r))
            had_page(r.id, made.get("id") if isinstance(made, dict) else None)
            if isinstance(made, dict):
                attribution.note(db, attribution.observe, "restaurant", r.id, made, bot, client=client)
                _settle(db)
            counts["exported"] += 1
        if pages:                               # an empty answer says nothing about any page
            for app_id, record in deleted.items():
                if record.page_gone_at is None and app_id not in owner:
                    removals.page_gone(db, app_id)
        db.commit()
        raised = {n["key"] for n in sync_notes.open_notes()}
        for key in base.keys():
            if (int(key) in seen or int(key) not in locals_) and "dining:gone:" + key in raised:
                sync_notes.clear("dining:gone:" + key)
            if int(key) not in locals_:
                base.drop(key)                  # gone from both sides
        base.save()
        return counts

    with _turn:
        return hub.with_source(SECTION, TITLE, run)


def describe(counts: Dict[str, Any]) -> str:
    said = "Restaurants ↔ Notion: {} pulled, {} new from Notion, {} exported, {} link checks written".format(
        counts["pulled"], counts["imported"], counts["exported"], counts["written"])
    return said + (", {} deleted here and trashed there".format(counts["trashed"]) if counts.get("trashed") else "")


def run_sync_job() -> str:
    """The scheduled half. Raises on a Notion failure, so the run is red."""
    from app.database import SessionLocal

    if not notion_hub.configured():
        return "Notion is not set up (NOTION_TOKEN, NOTION_SUPERAPP_PAGE), so there is nothing to sync with"
    from app.services import drop_alarms

    db = SessionLocal()
    try:
        with notion_hub.Hub() as hub:
            counts = sync(db, hub)
    except Exception:
        drop_alarms.drops_changed()             # what it pulled before failing is saved
        raise
    finally:
        db.close()
    log.info("dining: %s", describe(counts))
    if counts["pulled"] or counts["imported"]:
        drop_alarms.drops_changed()             # a star or a release rule may be among them
    return describe(counts)


# ── Write-back from a request ────────────────────────────────────────────────

def enabled() -> bool:
    """Date Night's own switch (DINING_NOTION_SYNC_ENABLED), for the edits' writes as for the jobs."""
    from app.config import settings

    return settings.dining_notion_sync_enabled


def _find_page(client, source: str, app_id: int) -> Optional[str]:
    """The page of a restaurant: the oldest, while a duplicate still shares its App id."""
    rows = list(client.query(source, filter={"property": "App id", "number": {"equals": app_id}}, archived=True))
    return rows[0]["id"] if rows else None


def _page_gone(app_id: int) -> None:
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        removals.page_gone(db, app_id)
        db.commit()
    finally:
        db.close()


def _now_of(app_id: int, wanted: Optional[set]) -> Optional[Dict[str, Any]]:
    """What to send of the row as it is now; None when it has been deleted since."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        r = db.get(Restaurant, app_id)
        if r is None:
            return None
        props = props_of(r)
        if wanted is not None:
            props = {k: v for k, v in props.items() if k in wanted}
        if r.meals is None:
            # Meals the app hasn't pulled yet (research fills them in Notion) must
            # not be cleared by a save made before the next sync. So the app never
            # empties Meals; that is done in Notion.
            props.pop("Meals", None)
        return props
    finally:
        db.close()


def _write(app_id: int, deleted: bool, wanted: Optional[set]) -> None:
    """One edit's write, in its turn. `wanted` columns update a page that exists
    and never create one (the hourly sync exports a new row whole)."""
    try:
        with _turn:
            try:
                props = None if deleted else _now_of(app_id, wanted)
                if props is None and not deleted:
                    return                      # its delete has a write of its own
                with notion_hub.Hub() as hub:
                    def run(client, source):
                        page = _find_page(client, source, app_id)
                        if props is None:
                            if page:
                                client.update_page(page, in_trash=True)
                        elif page:
                            client.update_page(page, props)
                        elif wanted is None:
                            client.create_page(source, props)
                    hub.with_source(SECTION, TITLE, run)
                if deleted:
                    _page_gone(app_id)
            finally:
                _waiting(app_id, -1)            # inside the turn: a pass that follows reads Notion as it is now
    except NotionError as exc:
        if deleted:
            log.warning("dining: restaurant %s was deleted here, but its Notion page is still there; the hourly "
                        "sync will trash it: %s", app_id, exc)
            return
        # A request must not fail because Notion was down, but the edit is now
        # only here, and the next sync will bring Notion's value back over it.
        log.warning("dining: could not write restaurant %s to Notion — the hourly sync will take "
                    "Notion's version: %s", app_id, exc)


def after_change(restaurant: Restaurant, deleted: bool = False,
                 fields: Optional[Iterable[str]] = None) -> None:
    """Send one restaurant's edit, already committed, to Notion. Never raises,
    never blocks a request unless `inline` (tests).

    `fields` (Notion's column names) sends only those columns: a star, a tip or
    a live check must not write the app's up-to-an-hour-old copy of everything
    else over a newer Notion edit. Every edit names them (`columns_of`); only a
    new restaurant goes whole."""
    if not notion_hub.configured() or not enabled() or restaurant.id is None:
        return
    args = (restaurant.id, deleted, None if deleted or fields is None else set(fields))
    _waiting(restaurant.id, 1)
    if inline:
        _write(*args)
        return
    threading.Thread(target=_write, args=args, name="notion-restaurant", daemon=True).start()
