"""Which Notion data sources the mirror keeps, and how each is found.

Two kinds, found the ways the sections already find them:

  * Under the SuperApp page (`core.notion_hub`): Date Night's Restaurants,
    Recipe Box's Recipes, NYC Today's Saved events, and Career's five.
  * The trip's own page (`apps/trip/sync.py`): the Itinerary and Places from
    `.env`, and the four guide databases the trip sync found beside them and
    remembered.

A source that cannot be found today (not shared, renamed, the trip not set
up) is reported and skipped; the others carry on.
"""

from __future__ import annotations

import logging
import os
from datetime import date
from typing import Dict, List, Optional

from core.notion import Client, NotionError, normalize_id
from core.notion_hub import Hub

log = logging.getLogger("core.mirror_sources")

HUB = (
    ("dining", "Restaurants"),
    ("kitchen", "Recipes"),
    ("city", "Saved events"),
    ("career", "Roles"),
    ("career", "Achievements"),
    ("career", "Talks"),
    ("career", "Education"),
    ("career", "Exclusions"),
)
TRIP_ENV = (("Itinerary", "TRIP_NOTION_ITINERARY"), ("Places", "TRIP_NOTION_PLACES"))
TRIP_GUIDE = {"days": "Trip days", "muertos": "Día de Muertos events", "crawls": "Crawls",
              "crawl_stops": "Crawl stops"}


def _trip_guide() -> Dict[str, str]:
    """The guide databases the trip sync found and kept, if it has run."""
    try:
        from apps.trip import db as trip_db
        from apps.trip.sync import _kept_guide
        conn = trip_db.connect()
        try:
            return _kept_guide(conn)
        finally:
            conn.close()
    except Exception as exc:                           # noqa: BLE001 — the trip may not be set up
        log.info("mirror: the trip's guide databases are not known yet (%s)", exc)
        return {}


def _other_trips(today: Optional[date] = None) -> List[Dict[str, str]]:
    """The Itinerary and Places of every trip beyond Mexico City's (whose databases `.env` names)
    that is current or still to come, from the trips the Trip section found in Notion: the offline
    pack carries the trips in use, not every trip there has been (a past trip's Places are
    hundreds of rows). `[{data_source, label}]`, labelled with the trip's name. `today` is for
    tests; left out, each trip is judged on its own clock, as `trips.listing` does."""
    try:
        from apps.trip import db as trip_db
        from apps.trip import trips as trip_trips

        conn = trip_db.connect()
        try:
            listed = trip_trips.listing(today, conn=conn)["trips"]
            rows = {r["id"]: r for r in conn.execute("SELECT id, itinerary_ds, places_ds FROM trips")}
        finally:
            conn.close()
    except Exception as exc:                           # noqa: BLE001 — the trips may not be set up
        log.info("mirror: other trips are not known yet (%s)", exc)
        return []
    out: List[Dict[str, str]] = []
    for t in listed:
        row = rows.get(t["id"])
        if t["default"] or not row or t["gone"] or not t["has_plan"] or t["state"] not in ("now", "soon"):
            continue
        for title, key in (("Itinerary", "itinerary_ds"), ("Places", "places_ds")):
            if row[key]:
                out.append({"data_source": normalize_id(row[key]), "label": "trip: {} / {}".format(t["name"], title)})
    return out


def resolve(client: Client) -> List[Dict[str, str]]:
    """[{data_source, label}] for every source that can be found now, and
    [{label, error}] for each that cannot."""
    out: List[Dict[str, str]] = []
    hub = Hub(client)
    for section, title in HUB:
        label = "{} / {}".format(section, title)
        try:
            out.append({"data_source": hub.source(section, title), "label": label})
        except NotionError as exc:
            out.append({"label": label, "error": str(exc)})
    for title, env in TRIP_ENV:
        found = normalize_id(os.environ.get(env) or "")
        if found:
            out.append({"data_source": found, "label": "trip / {}".format(title)})
    for key, found in _trip_guide().items():
        if found:
            out.append({"data_source": normalize_id(found), "label": "trip / {}".format(TRIP_GUIDE.get(key, key))})
    out.extend(_other_trips())
    return out
