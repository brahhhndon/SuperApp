"""Where each venue is, for the map (docs/specs/nyc-today.md: "List | Map toggle").

Two ways a venue gets a pin, in order of trust:

1. **The listing.** Dice, Songkick (schema.org `geo`), Eventbrite (the venue's
   address), Luma (when the address is shown, not obfuscated) and NYC Parks
   (`event:coordinates`) say where the event is. The parsers read it through
   `listing_coords`, which refuses a point outside the city's box and the two
   city centroids sources fall back to ("New York, NY" as a pin is City Hall,
   or a point in Queens for Eventbrite), since a pin on City Hall for a show in
   Bushwick is worse than no pin.
2. **A search, once per venue.** A venue no listing placed is looked up on
   Photon (photon.komoot.io, OpenStreetMap's search: free, no key; its page
   asks "please be fair - extensive usage will be throttled"). Inside the
   city's box only, at most one request a second, at most `RUN_LIMIT` a run,
   one run at a time, with a generic User-Agent naming no person or
   repository. The answer, found or not, is kept per venue in SQLite, so a
   venue is asked about once; a miss is asked again after `RETRY_MISS_DAYS`.
   A result counts only when it is plausibly the venue (`plausible`): its
   name shares the venue's name, or, for a query by street address, its house
   number is the address's. The first answer inside the box used to be taken
   as it came, so "Elsewhere" was pinned on the Greenpoint WWI Memorial.

Pure apart from SQLite and the `get` it is handed: city.py owns the route and
the thread, and tests pass a fake `get` with Photon's answer shape.
"""

from __future__ import annotations

import re
import sqlite3
import time as _time
import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

PHOTON_URL = "https://photon.komoot.io/api/"
# A generic name: never the repository, a person or an address.
USER_AGENT = "SelfHostedEventsMap/1.0 (personal, non-commercial)"
# The five boroughs and a little water: west, south, east, north.
NYC_BOX = (-74.27, 40.48, -73.68, 40.93)
# Where sources put "New York" when they don't know better.
CENTROIDS = ((40.7127753, -74.0059728), (40.73061, -73.935242), (40.6781784, -73.9441579))
CENTROID_EPS = 0.0008            # about 80 m
SPACING_SECONDS = 1.1            # never faster than one request a second
RUN_LIMIT = 30                   # venues asked about in one run
RETRY_MISS_DAYS = 30
# Searched pins kept before results were checked against the venue's whole
# name (2026-11-15, 9:30pm in New York; the first check, that midnight, let
# one shared word through) are asked about again.
NAME_CHECKED_SINCE = 1794796200.0
# Words in a venue's name that say nothing about which venue it is.
_NAME_FILLER = {
    "the", "a", "an", "and", "of", "at", "in", "on", "nyc", "ny", "new", "york", "brooklyn",
    "manhattan", "queens", "bronx", "bar", "club", "venue", "room", "hall", "theater", "theatre",
    "lounge", "cafe", "restaurant", "studio", "studios", "center", "centre", "space", "house",
}
TIMEOUT = 8.0
INPUT_LIMIT = 400                # venues one locate request may ask about

SCHEMA = """
CREATE TABLE IF NOT EXISTS venue_places (
    venue_key  TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    address    TEXT,
    lat        REAL,
    lon        REAL,
    origin     TEXT NOT NULL,          -- listing | osm | none
    checked_at REAL NOT NULL
);
"""

# Venue names that name no place: a pin for them would be a guess.
_GENERIC = {
    "", "see listing", "tba", "tbd", "various", "various locations", "online", "virtual",
    "multiple locations", "location tba", "secret location", "to be announced",
    "brooklyn", "manhattan", "queens", "bronx", "the bronx", "staten island", "new york",
    "new york city", "nyc", "brooklyn park", "manhattan park", "queens park", "bronx park",
    "staten island park",
    # A room, not a place: one listing's point for "Rooftop" is not every other's.
    "rooftop", "the rooftop", "main stage", "mainstage", "library", "backyard", "the backyard",
    "lobby", "courtyard", "upstairs", "downstairs", "garden", "the garden",
}


def _fold(text: Any) -> str:
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    s = s.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def venue_key(venue: Any, address: Any = "") -> str:
    """One key per place: the venue's folded name, else its address. '' when
    neither names a place (a subreddit, "See listing", a borough)."""
    name = _fold(venue)
    if name and name not in _GENERIC and not str(venue or "").strip().lower().startswith("r/"):
        return "v:" + name[:120]
    addr = _fold(address)
    if addr and addr not in _GENERIC and re.search(r"\d", addr):
        return "a:" + addr[:160]
    return ""


def in_city(lat: float, lon: float) -> bool:
    west, south, east, north = NYC_BOX
    return south <= lat <= north and west <= lon <= east


def listing_coords(lat: Any, lon: Any) -> Dict[str, float]:
    """{"lat", "lon"} for a point a listing gave, or {} when it is missing,
    unreadable, outside the city or one of the stand-in centroids."""
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return {}
    if la != la or lo != lo or not in_city(la, lo):          # NaN, or elsewhere
        return {}
    for cla, clo in CENTROIDS:
        if abs(la - cla) < CENTROID_EPS and abs(lo - clo) < CENTROID_EPS:
            return {}
    return {"lat": round(la, 6), "lon": round(lo, 6)}


def parse_pair(text: Any) -> Dict[str, float]:
    """"40.86, -73.93" (NYC Parks' `event:coordinates`; the first of several)."""
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)", str(text or ""))
    return listing_coords(m.group(1), m.group(2)) if m else {}


def connect(path: str) -> Optional[sqlite3.Connection]:
    import os

    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        return conn
    except Exception as exc:                       # noqa: BLE001 — the map is a convenience
        print(f"[venues] unavailable: {exc}")
        return None


def _put(conn, key: str, name: str, address: str, lat: Optional[float], lon: Optional[float],
         origin: str, now: float) -> None:
    conn.execute(
        "INSERT INTO venue_places (venue_key, name, address, lat, lon, origin, checked_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(venue_key) DO UPDATE SET "
        "name = excluded.name, address = excluded.address, lat = excluded.lat, lon = excluded.lon, "
        "origin = excluded.origin, checked_at = excluded.checked_at",
        (key, name[:200], (address or "")[:300], lat, lon, origin, now))


def remember_listed(conn, events: Iterable[Dict[str, Any]], now: Optional[float] = None) -> int:
    """Keep every point a listing gave, per venue. A listing's point replaces a
    searched one (it is the venue's own word); returns how many were kept."""
    now = _time.time() if now is None else now
    kept = 0
    for ev in events:
        if not isinstance(ev, dict) or not listing_coords(ev.get("lat"), ev.get("lon")):
            continue
        key = venue_key(ev.get("venue"), ev.get("address"))
        if not key:
            continue
        _put(conn, key, str(ev.get("venue") or ""), str(ev.get("address") or ""),
             float(ev["lat"]), float(ev["lon"]), "listing", now)
        kept += 1
    conn.commit()
    return kept


def _rows(conn, keys: Sequence[str]) -> Dict[str, sqlite3.Row]:
    out: Dict[str, sqlite3.Row] = {}
    keys = [k for k in dict.fromkeys(keys) if k]
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        q = "SELECT * FROM venue_places WHERE venue_key IN ({})".format(",".join("?" * len(chunk)))
        for r in conn.execute(q, chunk):
            out[r["venue_key"]] = r
    return out


def _wanted(row: Optional[sqlite3.Row], now: float) -> bool:
    """Whether a venue still needs asking about."""
    if row is None:
        return True
    if _unchecked(row):
        return True
    return row["origin"] == "none" and now - row["checked_at"] > RETRY_MISS_DAYS * 86400


def _unchecked(row: sqlite3.Row) -> bool:
    """A searched pin from before results were checked against the name."""
    return row["origin"] == "osm" and row["checked_at"] < NAME_CHECKED_SINCE


def _door(address: Any) -> str:
    """"627 5th Ave, Brooklyn" -> "627 5th": a house number and the street's
    first word, or "" when there is no house number."""
    m = re.match(r"\s*(\d+[a-z]?)\s+([a-z0-9]+)", _fold(str(address or "").split(",")[0]))
    return "{} {}".format(m.group(1), m.group(2)) if m else ""


def _same_door(kept: Any, asked: Any) -> bool:
    """Whether two addresses can be one place: either has no house number, or
    they agree on it."""
    a, b = _door(kept), _door(asked)
    return not a or not b or a == b


def locate(conn, items: Sequence[Dict[str, Any]], now: Optional[float] = None
           ) -> Tuple[List[Optional[Dict[str, Any]]], List[Tuple[str, str, str]]]:
    """For each {venue, address}: its pin ({lat, lon, origin}) or None, in the
    same order; and the venues still to look up, as (key, venue, address)."""
    now = _time.time() if now is None else now
    keyed = [(venue_key(i.get("venue"), i.get("address")), i) for i in items if isinstance(i, dict)]
    rows = _rows(conn, [k for k, _ in keyed])
    pins: List[Optional[Dict[str, Any]]] = []
    todo: Dict[str, Tuple[str, str, str]] = {}
    for key, item in keyed:
        row = rows.get(key) if key else None
        if row is not None and not _same_door(row["address"], item.get("address")):
            # Another place of the same name (Nov 15 review): its pin is not
            # this one's, and looking this one up would overwrite it.
            pins.append(None)
            continue
        if row is not None and row["lat"] is not None and not _unchecked(row):
            pins.append({"lat": row["lat"], "lon": row["lon"], "origin": row["origin"]})
            continue
        pins.append(None)
        if key and _wanted(row, now) and key not in todo:
            todo[key] = (key, str(item.get("venue") or "")[:200], str(item.get("address") or "")[:300])
    return pins, list(todo.values())


def stamp(conn, events: List[Dict[str, Any]], now: Optional[float] = None) -> List[Tuple[str, str, str]]:
    """Give each event without a point its venue's pin, if one is known
    (`geo`: "listing" or "osm"). Returns the venues still to look up."""
    for ev in events:
        if isinstance(ev, dict) and listing_coords(ev.get("lat"), ev.get("lon")):
            ev.setdefault("geo", "listing")
    bare = [ev for ev in events if isinstance(ev, dict) and "geo" not in ev]
    pins, todo = locate(conn, bare, now)
    for ev, pin in zip(bare, pins):
        if pin:
            ev["lat"], ev["lon"], ev["geo"] = pin["lat"], pin["lon"], pin["origin"]
    return todo


def _query(venue: str, address: str) -> str:
    """An address with a house number finds the door (Photon matches a name and
    a full address together worse than either); a bare name needs the city."""
    if address and re.search(r"\d", address):
        return address
    return "{}, {}".format(venue, address) if address else "{}, New York".format(venue)


def _name_words(text: Any) -> List[str]:
    return [w for w in _fold(text).split() if w not in _NAME_FILLER]


def plausible(venue: str, address: str, props: Dict[str, Any]) -> bool:
    """Whether a Photon result (its `properties`) can be this venue.

    A query by street address must come back with that house number, or with
    the venue's name. A query by name must come back with a name that shares
    the venue's distinctive words ("Elsewhere" is not the "Greenpoint WWI
    Memorial"; "Brooklyn Bowl" is not "Brooklyn Steel")."""
    props = props or {}
    name = str(props.get("name") or "")
    want, got = _name_words(venue), _name_words(name)
    if want and got:
        # The same distinctive words, or the same letters run together ("Babys
        # All Right" / "Baby's AllRight"). Sharing one word was enough before
        # Nov 15, and "Union Pool" was pinned on Union Hall, "Blue Note" on Blue
        # Bottle Coffee, "Brooklyn Museum" on the Children's Museum.
        if set(want) == set(got) or "".join(want) == "".join(got):
            return True
    elif not want and venue and _fold(venue) and _fold(venue) == _fold(name):
        return True                                  # a name made only of filler words, matched whole
    if _query(venue, address) == address:
        number = re.match(r"\s*(\d+[a-z]?)", _fold(address))
        house = _fold(props.get("housenumber"))
        return bool(number and house and number.group(1) == house.split()[0])
    return False


def photon(venue: str, address: str, get: Callable[..., Any]) -> Optional[Dict[str, float]]:
    """The first Photon match inside the city that is plausibly the venue
    (`plausible`), or None. Raises on a refused or failed request (the run
    stops; nothing is recorded as a miss)."""
    west, south, east, north = NYC_BOX
    reply = get(PHOTON_URL, params={
        "q": _query(venue, address), "limit": 3, "lang": "en",
        "bbox": "{},{},{},{}".format(west, south, east, north),
        "lat": 40.70, "lon": -73.95,
    }, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    if getattr(reply, "status_code", 0) != 200:
        raise RuntimeError("Photon answered {}".format(getattr(reply, "status_code", "nothing")))
    for feature in (reply.json() or {}).get("features") or []:
        try:
            lon, lat = (float(x) for x in feature["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        point = listing_coords(lat, lon)
        if point and plausible(venue, address, feature.get("properties") or {}):
            return point
    return None


def run(conn, todo: Sequence[Tuple[str, str, str]], get: Callable[..., Any],
        sleep: Callable[[float], None] = _time.sleep, now: Callable[[], float] = _time.time,
        limit: int = RUN_LIMIT) -> Dict[str, int]:
    """Look up to `limit` venues, one a second, keeping each answer. Stops at
    the first failed request, so a throttled Photon is not asked thirty times."""
    found = missed = asked = 0
    for i, (key, venue, address) in enumerate(list(todo)[:limit]):
        if i:
            sleep(SPACING_SECONDS)
        asked += 1
        try:
            point = photon(venue, address, get)
        except Exception as exc:                   # noqa: BLE001
            print(f"[venues] lookup stopped: {exc}")
            break
        if point:
            _put(conn, key, venue, address, point["lat"], point["lon"], "osm", now())
            found += 1
        else:
            _put(conn, key, venue, address, None, None, "none", now())
            missed += 1
        conn.commit()
    return {"asked": asked, "found": found, "missed": missed}
