"""What of the mirror the owner's partner may receive (security review, 2026-11-14).

`/api/sync` and `/api/events` are open to her (core/access.py PARTNER_RULES), and a row
she receives is kept on her device. So her read of the mirror is decided here, and the
default at every level is no:

  * **Sources.** Only a label named in `SOURCES` is hers. Career's, NYC Today's saved
    events (his, copied to Notion; hers come from /api/city/saved), a source with no
    label, and anything added to `core.mirror_sources` tomorrow are not, until someone
    names them here.
  * **Properties.** Of a source that is hers, only the properties listed for it. The
    lists are what her own routes already give her, less his tooling:
      - Date Night's restaurants: what /api/dining/restaurants serves her, without his
        star (`Starred` is his; hers is the app's own), the live check that names an
        evening (`Last live check`, the F10 finding), the link checker's notes and
        dates, Measure's dates and the platform's venue id. A property Notion has and
        the app never wrote (a relation to the nights, a rollup, a "Notes") is not
        listed, so it is not sent.
      - Recipe Box's recipes: without his rating and favorite (hers are kept apart and
        never in Notion; /api/kitchen shows her his as `otherRating`), the audits and
        the edit stamp.
      - The trip's databases: what the Trip section reads from them. It is shared by
        nature; only the people and timestamp properties Notion adds are left out.
  * **Rows.** A trip marked private is not hers, whichever of its databases a row is
    in, and a trip the Trip section does not know is not either. A planned night
    (Date Night's Planned nights, not mirrored yet: `core.mirror_sources` keeps
    `planned_nights_sync` on its own) is redacted exactly as `apps/dining/app/viewer.night`
    does: a surprise is "Busy" holding its date and status, and a night the app does
    not know is not sent at all.

`core.mirror` also changes *when* she is told: a row reaches her only when what she
may see of it changed, so a live check on the evening of a surprise (which touches only
properties she never receives) does not re-deliver that restaurant to her at that
moment. And `scope` changes whenever her set of sources or these rules do, so her
device drops its copy and reads again rather than keeping rows that are no longer hers.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, Iterable, Optional, Tuple

log = logging.getLogger("core.mirror_partner")

BUSY = "Busy"       # apps/dining/app/viewer.py BUSY

RESTAURANT_PROPS = (
    "Name", "Neighborhood", "Borough", "Cuisine", "Price", "Michelin", "Difficulty", "Platform",
    "Drop type", "Days out", "Drop hour", "Drop minute", "Open days", "Meals", "Speed tier",
    "Speed note", "Booking link", "Link verified", "Tip", "Closed", "Open dates", "Sources",
    "Last researched", "App id",
)
PLANNED_NIGHT_PROPS = ("Name", "Date", "Status", "Reservation time", "Notes", "App id")
RECIPE_PROPS = (
    "Title", "Category", "Status", "Cuisine", "Protein", "Prep (min)", "Cook (min)", "Passive (min)",
    "Passive why", "Servings", "Difficulty", "Source", "Notes", "Swaps", "Time saver", "Ingredients",
    "Instructions", "Equipment", "Last cooked", "Times cooked", "App id",
)
# apps/trip/sync.py EXPECTED
ITINERARY_PROPS = (
    "Stop", "Day", "Date", "Time", "Order", "Kind", "Place", "Address", "Booking", "Confirmation", "Link",
    "Notes", "Optional", "Reservation status", "Confirmation #", "Platform", "Party size", "Cancel by",
    "Reconfirm by", "Cancellation policy",
)
PLACES_PROPS = (
    "Name", "Type", "Zone", "Priority", "Status", "Hours", "How to book", "Reserve", "Categories", "Website",
    "Phone", "Booking link", "Google Maps",
)
# What apps/trip/guide.py reads from the four guide databases.
GUIDE_PROPS = (
    "Name", "Date", "Headline", "Warning", "Día de Muertos day", "Forecast", "High (°F)", "Low (°F)",
    "Rain chance (%)", "Sunrise / sunset", "Bookings", "Events", "Closures", "Calendar", "Event", "When",
    "Time", "Place", "Address", "Status", "2026 status", "Best time", "Can't miss", "Cost", "Crawl",
    "Emoji", "Getting there", "Itinerary", "Notes", "Order", "Sources", "Verified",
)

# label (core/mirror_sources.py) -> the properties she may receive. Nothing else is hers.
SOURCES: Dict[str, Tuple[str, ...]] = {
    "dining / Restaurants": RESTAURANT_PROPS,
    "dining / Planned nights": PLANNED_NIGHT_PROPS,
    "kitchen / Recipes": RECIPE_PROPS,
    "trip / Itinerary": ITINERARY_PROPS,
    "trip / Places": PLACES_PROPS,
    "trip / Trip days": GUIDE_PROPS,
    "trip / Día de Muertos events": GUIDE_PROPS,
    "trip / Crawls": GUIDE_PROPS,
    "trip / Crawl stops": GUIDE_PROPS,
}
# Another trip's databases ("trip: Tokyo / Places", mirror_sources._other_trips): hers only
# when the Trip section knows that trip and it is not private.
OTHER_TRIP = re.compile(r"^trip: .+ / (Itinerary|Places)$")

CONTEXT_SECONDS = 5.0


@dataclass(frozen=True)
class Context:
    """What decides her rows beyond the mirror itself, read once every few seconds.
    `None` in a field means it could not be read, and what depends on it is withheld."""

    trip_sources: Optional[FrozenSet[str]] = None        # every database of a trip she may see
    private_sources: Optional[FrozenSet[str]] = None     # every database of a trip she may not
    default_private: Optional[bool] = None               # Mexico City's own (its databases are in .env)
    surprise_nights: Optional[FrozenSet[int]] = None     # planned nights marked a surprise, by app id
    at: float = field(default=0.0, compare=False)


def _norm(value: Any) -> str:
    from core.notion import normalize_id
    return normalize_id(value or "")


def _trips() -> Dict[str, Any]:
    from apps.trip import db as trip_db
    from apps.trip import scope as trip_scope

    conn = trip_db.connect()
    try:
        rows = conn.execute("SELECT id, itinerary_ds, places_ds, private, hidden_at FROM trips").fetchall()
    finally:
        conn.close()
    shown, hidden, default_private = set(), set(), False
    for r in rows:
        mine = {_norm(r["itinerary_ds"]), _norm(r["places_ds"])} - {""}
        private = bool(r["private"])
        if r["id"] == trip_scope.DEFAULT_TRIP_ID:
            default_private = private
        if private or r["hidden_at"]:
            hidden |= mine
        else:
            shown |= mine
    return {"trip_sources": frozenset(shown - hidden), "private_sources": frozenset(hidden),
            "default_private": default_private}


def _surprises() -> FrozenSet[int]:
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import PlannedNight

    session = SessionLocal()
    try:
        return frozenset(session.scalars(select(PlannedNight.id).where(PlannedNight.surprise.is_(True))).all())
    finally:
        session.close()


# Replaced in tests; each failing on its own withholds only what depends on it.
READERS: Dict[str, Callable[[], Any]] = {"trips": _trips, "surprises": _surprises}

_lock = threading.Lock()
_cached: Optional[Context] = None


def context(fresh: bool = False) -> Context:
    global _cached
    with _lock:
        if not fresh and _cached is not None and time.monotonic() - _cached.at < CONTEXT_SECONDS:
            return _cached
    values: Dict[str, Any] = {}
    try:
        values.update(READERS["trips"]())
    except Exception as exc:                          # noqa: BLE001 — withheld, never guessed
        log.info("mirror: the trips could not be read, so no trip rows go to the partner: %s", exc)
    try:
        values["surprise_nights"] = frozenset(READERS["surprises"]())
    except Exception as exc:                          # noqa: BLE001
        log.info("mirror: the surprises could not be read, so no planned night goes to the partner: %s", exc)
    ctx = Context(at=time.monotonic(), **values)
    with _lock:
        _cached = ctx
    return ctx


def forget() -> None:
    """Drop the cached context (tests, and after a change that must show at once)."""
    global _cached
    with _lock:
        _cached = None


def allowed(label: str, data_source: str, ctx: Context) -> Optional[Tuple[str, ...]]:
    """The properties of this source she may receive, or None: not hers."""
    label = label or ""
    if label.startswith("trip"):
        if ctx.trip_sources is None or ctx.private_sources is None or ctx.default_private is None:
            return None
        if data_source in ctx.private_sources:
            return None
        if label in SOURCES:
            return None if ctx.default_private else SOURCES[label]
        found = OTHER_TRIP.match(label)
        if found and data_source in ctx.trip_sources:
            return SOURCES["trip / " + found.group(1)]
        return None
    return SOURCES.get(label)


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def _planned_night(props: Dict[str, Any], ctx: Context) -> Optional[Dict[str, Any]]:
    """viewer.night(): a surprise is "Busy" on its date; a night the app does not know is not hers."""
    if ctx.surprise_nights is None:
        return None
    night = _int(props.get("App id"))
    if night is None:
        return None
    if night in ctx.surprise_nights:
        return {"Name": BUSY, "Date": props.get("Date"), "Status": props.get("Status"), "App id": night,
                "locked": True}
    return props


ROWS: Dict[str, Callable[[Dict[str, Any], Context], Optional[Dict[str, Any]]]] = {
    "dining / Planned nights": _planned_night,
}


def view(label: str, data_source: str, props: Dict[str, Any], ctx: Context) -> Optional[Dict[str, Any]]:
    """The row as she may receive it, or None: not hers."""
    names = allowed(label, data_source, ctx)
    if names is None:
        return None
    shown = {name: props[name] for name in names if name in props}
    rule = ROWS.get(label or "")
    return rule(shown, ctx) if rule else shown


def digest(label: str, data_source: str, props_json: str, trashed: bool, ctx: Context) -> str:
    """A fingerprint of what she would receive of one row: it changes exactly when that does."""
    if trashed:
        seen: Any = "gone"
    else:
        shown = view(label, data_source, json.loads(props_json or "{}"), ctx)
        seen = "none" if shown is None else shown
    return hashlib.sha256(json.dumps(seen, sort_keys=True, ensure_ascii=False, default=str)
                          .encode("utf-8")).hexdigest()[:32]


RULES = hashlib.sha256(json.dumps({"sources": SOURCES, "rows": sorted(ROWS), "other": OTHER_TRIP.pattern},
                                  sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def scope(sources: Iterable[Tuple[str, str]], ctx: Context) -> str:
    """Names her current read: which sources, under which rules, and (for planned nights)
    which are surprises. A device holding a copy under another scope starts again."""
    kept = sorted(sources)
    nights = sorted(ctx.surprise_nights or ()) if any(label == "dining / Planned nights" for _ds, label in kept) else None
    return hashlib.sha256(json.dumps({"rules": RULES, "sources": kept, "nights": nights},
                                     sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
