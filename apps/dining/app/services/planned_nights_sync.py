"""Date Night's planned nights and Notion, both ways.

The **Planned nights** database under *Date Night* on the SuperApp page
(2026-10-25): a row per night out, so the owner, or the assistant that works in
his Notion, can plan one there. A person's fields — the date, the restaurant
(a relation to Restaurants) or a name for somewhere not on the list, the
status, the reservation time, notes — go both ways, decided field by field
against the last agreement (`core/two_way.py`). The app's own field, whether a
calendar hold exists, is written and never read back.

**The calendar stays a button press.** SPEC §8: no code path writes to the
calendar on its own, and a sync is a code path. So a night planned in Notion
appears in the app with its Hold button, and a night whose hold exists and
which Notion moves — another day, a booked time — is raised in Needs-you
(`core/sync_notes.py`): the hold now says the wrong thing until someone
presses the button. A time typed in Notion is read as 7:30pm or 19:30.

One night per date is the table's own rule. A night added or moved in Notion
onto a date that already has one is not taken, and Needs-you says so.

Nights from a week ago on are synced; older ones are left alone on both sides.
A pass runs every five minutes and a few seconds after an edit in the app.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import date as date_type
from datetime import timedelta
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core import attribution, clock, notion_hub, sync_notes, two_way
from core.notion import NotionError, flatten, p_checkbox, p_date, p_number, p_relation, p_select, p_text, p_title

from app.models import PLAN_STATUSES, PlannedNight, Restaurant

log = logging.getLogger("dining.notion.nights")

SECTION = "dining"
TITLE = "Planned nights"
RESTAURANTS = "Restaurants"
KEY = notion_hub.KEY
EVERY_MINUTES = 5
AFTER_EDIT_SECONDS = 3
BACK_DAYS = 7
FIELDS = ("date", "restaurant_id", "name", "status", "time", "notes")
STATUS_NAMES = {s: s.capitalize() for s in PLAN_STATUSES}
_STATUS_OF = {v.casefold(): k for k, v in STATUS_NAMES.items()}
_TIME = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?\s*m?\.?\s*$", re.IGNORECASE)

inline = False


def parse_time(value: Optional[str]) -> Optional[str]:
    """'7:30pm', '7 PM', '19:30' → '19:30'; anything else None."""
    m = _TIME.match(value or "")
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "p" else 0)
    if hour > 23 or minute > 59:
        return None
    return "{:02d}:{:02d}".format(hour, minute)


def twelve(hhmm: Optional[str]) -> str:
    if not hhmm:
        return ""
    hour, minute = (int(p) for p in hhmm.split(":"))
    # Bare, without "(noon)": this is Notion's Reservation time, which
    # parse_time reads back whole.
    return clock.twelve(hour, minute, False)


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def ours(n: PlannedNight, names: Dict[int, str]) -> Dict[str, Any]:
    return {f: two_way.norm(v) for f, v in {
        "date": n.date.isoformat(), "restaurant_id": n.restaurant_id,
        "name": n.custom_name or names.get(n.restaurant_id or 0, ""),
        "status": STATUS_NAMES.get(n.status or "planned"), "time": n.reservation_time, "notes": n.notes,
        # Not in FIELDS: never merged, never sent to Notion. Remembered so a night put back is still hidden.
        "surprise": bool(n.surprise)}.items()}


def props_of(n: PlannedNight, names: Dict[int, str], pages: Dict[int, str]) -> Dict[str, Any]:
    page = pages.get(n.restaurant_id or 0)
    return {"Name": p_title(n.custom_name or names.get(n.restaurant_id or 0, "")),
            "Date": p_date(n.date.isoformat()), "Restaurant": p_relation([page] if page else []),
            "Status": p_select(STATUS_NAMES.get(n.status or "planned")),
            "Reservation time": p_text(twelve(n.reservation_time)), "Notes": p_text(n.notes),
            "Calendar hold": p_checkbox(bool(n.calendar_event_id)), KEY: p_number(n.id)}


def _apply(n: PlannedNight, values: Dict[str, Any], names: Dict[int, str]) -> None:
    n.date = date_type.fromisoformat(values["date"])
    n.restaurant_id = values.get("restaurant_id")
    name = values.get("name")
    n.custom_name = None if n.restaurant_id and name == names.get(n.restaurant_id) else name
    n.status = _STATUS_OF.get((values.get("status") or "").casefold(), "planned")
    n.reservation_time = values.get("time")
    n.notes = values.get("notes")


def next_id(db: Session, also: Iterable[Optional[int]] = ()) -> int:
    """The id for a new night: above every one Notion may still hold a page for. SQLite gives a deleted
    or lost night's id to the next one planned, which then overwrote the old night's page."""
    try:
        agreed = [int(k) for k in two_way.Base(SECTION, "nights").keys()]
    except Exception:                               # noqa: BLE001 — planning a night never waits on this
        log.exception("dining: the last agreement with Notion could not be read")
        agreed = []
    return max([db.scalar(select(func.max(PlannedNight.id))) or 0, *agreed, *(k for k in also if k)]) + 1


def sync(db: Session, hub: notion_hub.Hub, today: Optional[date_type] = None) -> Dict[str, Any]:
    counts = {"pulled": 0, "pushed": 0, "imported": 0, "exported": 0, "removed": 0, "unchanged": 0}
    today = today or date_type.today()
    cutoff = (today - timedelta(days=BACK_DAYS)).isoformat()
    names = dict(db.execute(select(Restaurant.id, Restaurant.name)).all())

    from app.services import drop_alarms

    def restaurant_pages(client, source):
        out = {}
        flats = [flatten(page) for page in client.query(source)]
        # Without it every night would lose its restaurant.
        notion_hub.require_key(flats, RESTAURANTS)
        for flat in flats:
            rid = _int(flat["props"].get(KEY))
            if rid is not None:
                out[rid] = flat["id"]
        return out

    pages = hub.with_source(SECTION, RESTAURANTS, restaurant_pages)
    restaurant_of_page = {p.replace("-", ""): rid for rid, p in pages.items()}

    def run(client, source):
        base = two_way.Base(SECTION, "nights")
        base.agreed_with(source)
        gone = {int(k) for k in two_way.deletions(SECTION, "nights")}
        nights = {n.id: n for n in db.scalars(select(PlannedNight).where(PlannedNight.date >= today - timedelta(
            days=BACK_DAYS)))}
        taken = {n.date.isoformat(): n.id for n in db.scalars(select(PlannedNight))}
        seen, aged = set(), {}
        bot = attribution.bot_id(client)          # who made and last edited each page, as Notion says

        def theirs(props: Dict[str, Any]) -> Dict[str, Any]:
            related = [restaurant_of_page.get((p or "").replace("-", "")) for p in (props.get("Restaurant") or [])]
            raw_time = props.get("Reservation time")
            time = parse_time(raw_time)
            if raw_time and time is None:
                log.warning("dining: %r is not a time; the reservation time is left as it was", raw_time)
            return {f: two_way.norm(v) for f, v in {
                "date": notion_hub.date_start(props.get("Date")) or None,
                "restaurant_id": next((r for r in related if r), None), "name": props.get("Name"),
                "status": STATUS_NAMES.get(_STATUS_OF.get((props.get("Status") or "").casefold(), "")),
                "time": time, "notes": props.get("Notes"), "_bad_time": bool(raw_time and time is None)}.items()}

        def clash(night_label: str, day: str, key: str) -> None:
            sync_notes.note("dining:clash:{}".format(key), "dining",
                            "{} can't move to {}: that night is already planned".format(night_label, day),
                            "One night out per date. Change one of them in Notion or in the app.", "/dining")

        found = list(client.query(source))
        flats = [flatten(page) for page in found]
        notion_hub.require_key(flats, TITLE)
        there = {_int(f["props"].get(KEY)) for f in flats}
        agreed = [int(k) for k in base.keys() if ((base.get(k) or {}).get("date") or "") >= cutoff]
        agreed = [k for k in agreed if k in nights or k not in gone]
        put_back = {int(k) for k in base.being_put_back()} - (gone - set(nights))
        for lost, where in (([k for k in agreed if k not in nights and k in there], "the app"),
                            ([k for k in agreed if k in nights and k not in there], "Notion")):
            lost = [k for k in lost if k not in put_back]
            # Too many to have been deleted by hand: a restored or emptied database (two_way.wholesale).
            if two_way.wholesale(len(lost), len(agreed)):
                put_back.update(lost)
                sync_notes.note("dining:putback:{}".format("app" if where == "the app" else "notion"), "dining",
                                "{} planned nights went missing from {} at once and were put back".format(
                                    len(lost), where),
                                "That looks like a restored or emptied database, not a deletion. If you did mean to "
                                "delete them, delete them again a few at a time.", "/dining", level="today")
        base.put_back(str(k) for k in put_back)
        # Those being put back first, so a new night can't be given the id one of them is coming back under.
        for page, flat in sorted(zip(found, flats), key=lambda p: _int(p[1]["props"].get(KEY)) not in put_back):
            props = flat["props"]
            notion = theirs(props)
            key = _int(props.get(KEY))
            if notion["date"] and notion["date"] < cutoff:
                if key is not None:
                    aged[key] = flat["id"]
                continue
            n = nights.get(key) if key is not None else None
            if n is None:
                if key is not None and base.get(str(key)) is not None and key not in put_back:
                    client.update_page(flat["id"], in_trash=True)      # deleted in the app
                    base.drop(str(key))
                    counts["removed"] += 1
                    continue
                if not notion["date"] or not (notion["name"] or notion["restaurant_id"]):
                    log.warning("dining: a planned night needs a date and a restaurant or name (%s)", flat["url"])
                    continue
                if notion["date"] in taken:
                    clash(notion["name"] or "A night", notion["date"], "new:" + flat["id"])
                    continue
                n = PlannedNight(id=key if key in put_back else next_id(db, there), date=date_type.fromisoformat(notion["date"]))
                _apply(n, {**notion, "status": notion["status"] or "Planned"}, names)
                if key is not None:
                    # Notion has no Surprise column. A night the app once had keeps what it was; with no
                    # record it comes back hidden from the partner, since showing it can't be undone.
                    old = db.get(PlannedNight, key)     # one from before the window, moved back into it
                    was = old.surprise if old else (base.get(str(key)) or {}).get("surprise")
                    n.surprise = was is not False
                    if was is None:
                        sync_notes.note("dining:surprise:{}".format(flat["id"]), "dining",
                                        "{} came back from Notion as a surprise".format(notion["name"] or "A night"),
                                        "The app had no record of whether it was one, so your partner sees only "
                                        "\"Busy\". Switch Surprise off if it isn't.", "/dining", level="today")
                db.add(n)
                db.flush()
                taken[notion["date"]] = n.id
                nights[n.id] = n
                if key not in put_back:
                    drop_alarms.unskip(db, n)
                client.update_page(flat["id"], {KEY: p_number(n.id),
                                                "Calendar hold": p_checkbox(False)})
                # Kept now, the row and then the base: a later call that fails would undo the row and leave
                # the page its id, which the next pass would read as a night the app had lost.
                db.commit()
                base.set(str(n.id), ours(n, names))
                base.save()
                seen.add(n.id)
                attribution.note(db, attribution.observe, "night", n.id, page, bot, client=client)
                sync_notes.clear("dining:clash:new:" + flat["id"])
                counts["imported"] += 1
                continue

            seen.add(n.id)
            attribution.note(db, attribution.observe, "night", n.id, page, bot, client=client)
            mine = ours(n, names)
            if notion["_bad_time"]:
                notion["time"] = mine["time"]
            before = base.get(str(n.id))
            pull, push, conflicts = two_way.merge(before, mine, notion, FIELDS)
            for f in ("date", "status"):
                if f in pull and not pull[f]:
                    del pull[f]
                    push[f] = mine[f]
            if "date" in pull and taken.get(pull["date"], n.id) != n.id:
                clash(mine["name"] or "A night", pull["date"], str(n.id))
                del pull["date"]
            else:
                sync_notes.clear("dining:clash:{}".format(n.id))
            if pull:
                old_day, old_time = mine["date"], mine["time"]
                taken.pop(old_day, None)
                _apply(n, {**mine, **pull}, names)
                taken[n.date.isoformat()] = n.id
                if {"date", "restaurant_id", "status"} & set(pull):
                    drop_alarms.unskip(db, n)
                if n.calendar_event_id and ("date" in pull or "time" in pull):
                    sync_notes.note(
                        "dining:hold:{}".format(n.id), "dining",
                        "{}'s calendar hold is out of date".format(mine["name"] or "A night"),
                        "Moved in Notion to {}{}; the hold still says {}{}. Open the night and fix the hold — "
                        "the app never changes your calendar on its own.".format(
                            n.date.isoformat(), " at " + twelve(n.reservation_time) if n.reservation_time else "",
                            old_day, " at " + twelve(old_time) if old_time else ""),
                        "/dining", level="today")
                for field, a, b in conflicts:
                    sync_notes.note("dining:night:{}:{}".format(n.id, field), "dining",
                                    "{}: {} changed in the app and in Notion".format(mine["name"] or "A night", field),
                                    "Kept Notion's ({}). The app had: {}.".format(b or "empty", a or "empty"),
                                    "/dining", level="today")
                counts["pulled"] += 1
            replaced = two_way.replaced(before, push, notion)
            if replaced:
                sync_notes.note("dining:night:{}:replaced".format(n.id), "dining",
                                "{}: the app's version replaced Notion's".format(mine["name"] or "A night"),
                                "There was no record of the last sync, so the app's was kept. Notion had: {}.".format(
                                    "; ".join("{}: {}".format(f, notion.get(f)) for f in replaced)),
                                "/dining", level="today")
            want = props_of(n, names, pages)
            hold = bool(n.calendar_event_id)
            if push or bool(props.get("Calendar hold")) != hold:
                client.update_page(flat["id"], want if push else {"Calendar hold": want["Calendar hold"]})
                counts["pushed"] += 1 if push else 0
            if not (pull or push):
                counts["unchanged"] += 1
            if not hold:
                sync_notes.clear("dining:hold:{}".format(n.id))
            base.set(str(n.id), ours(n, names))

        for nid, n in list(nights.items()):
            if nid in seen:
                continue
            if nid in aged:
                client.update_page(aged[nid], props_of(n, names, pages))
                base.set(str(nid), ours(n, names))
                counts["pushed"] += 1
                continue
            if base.get(str(nid)) is not None and nid not in put_back:
                # Deleted in Notion.
                if n.calendar_event_id:
                    sync_notes.note("dining:hold:{}".format(nid), "dining",
                                    "{}'s night was deleted in Notion; its calendar hold is still there".format(
                                        n.display_name), "Delete the event in your calendar if the night is off.",
                                    "/dining", level="today")
                db.delete(n)
                base.drop(str(nid))
                counts["removed"] += 1
                continue
            made = client.create_page(source, props_of(n, names, pages))
            if isinstance(made, dict):
                attribution.note(db, attribution.observe, "night", nid, made, bot, client=client)
            base.set(str(nid), ours(n, names))
            counts["exported"] += 1
        for key in list(base.keys()):
            if int(key) not in nights and ((base.get(key) or {}).get("date") or "") < cutoff:
                base.drop(key)
        db.commit()
        base.save()
        two_way.undeleted(SECTION, "nights", *gone)
        return counts

    return hub.with_source(SECTION, TITLE, run)


def describe(counts: Dict[str, Any]) -> str:
    return "Planned nights ↔ Notion: {} from Notion, {} to Notion, {} new from Notion, {} exported, {} removed".format(
        counts["pulled"], counts["pushed"], counts["imported"], counts["exported"], counts["removed"])


_run_lock = threading.Lock()


def run_sync_job() -> str:
    from app.database import SessionLocal

    if not notion_hub.configured():
        return "Notion is not set up (NOTION_TOKEN, NOTION_SUPERAPP_PAGE), so there is nothing to sync with"
    with _run_lock:
        db = SessionLocal()
        try:
            with notion_hub.Hub() as hub:
                counts = sync(db, hub)
        finally:
            db.close()
    log.info("dining: %s", describe(counts))
    return describe(counts)


_pending: Dict[str, threading.Timer] = {}
_pending_lock = threading.Lock()


def deleted(night_id: int) -> None:
    """A night a person removed in the app, not one a lost database lacks. Called before the row goes."""
    two_way.deleted(SECTION, "nights", night_id)


def after_change() -> None:
    """A night planned, changed or removed in the app: a pass a few seconds
    from now. Never raises; a failure waits for the five-minute pass."""
    if inline or not notion_hub.configured():
        return

    def run() -> None:
        with _pending_lock:
            _pending.pop("nights", None)
        try:
            run_sync_job()
        except NotionError as exc:
            log.warning("dining: could not send the planned-night edit to Notion; the next pass will: %s", exc)
        except Exception:                       # noqa: BLE001 — a thread must not die silently
            log.exception("dining: the planned-nights sync after an edit failed")

    with _pending_lock:
        old = _pending.get("nights")
        if old is not None:
            old.cancel()
        timer = threading.Timer(AFTER_EDIT_SECONDS, run)
        timer.daemon = True
        _pending["nights"] = timer
        timer.start()


__all__ = ["after_change", "deleted", "describe", "next_id", "parse_time", "run_sync_job", "sync", "twelve"]
