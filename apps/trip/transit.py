"""Real travel times between stops, from the Google Routes API (`computeRoutes`), with a walk as the fallback.

**Off until configured.** It asks Google only with `GOOGLE_MAPS_API_KEY` set and the Routes API
enabled on that key (the same key the stay search uses, apps/trip/geocode.py). Without one, every
leg and "Leave by" is the straight-line walking estimate the app has always shown (nearby.py), and
says so.

**The request, from Google's own pages** (verified 2026-11-14,
developers.google.com/maps/documentation/routes): `POST
https://routes.googleapis.com/directions/v2:computeRoutes` with the key in `X-Goog-Api-Key` and a
field mask in `X-Goog-FieldMask`. The mask asks for `routes.duration,routes.distanceMeters` and
nothing else. A transit route names its time in `departureTime` (RFC 3339 UTC, from 7 days back to
100 days ahead); routing preferences for transit go inside `transitPreferences`, so none is sent.
Nothing traffic-aware is asked (`TRAFFIC_AWARE` is what makes a request Pro), so each call is
**Compute Routes Essentials: 10,000 free a month, then $5 per 1,000**.

**Kept a week** per leg, mode and hour of departure, so a day's legs are asked about once, and a cap
(`transit_monthly_calls`, 2,000 by default, a fifth of the free calls) stops new calls for the month.
A refusal or an outage is kept too, for ERROR_KEEP_MINUTES, so a screen opened again and again while
Google is refusing does not spend the month's calls on the same leg. "Leave by" leaves now, so its
leg is kept by the hour it is asked in: at 9pm it is not the time the Metro took at noon.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from apps.trip import db, scope
from apps.trip.nearby import distance_m, walk_minutes

log = logging.getLogger("trip.transit")

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = "routes.duration,routes.distanceMeters"
TIMEOUT = 8.0
KEEP_DAYS = 7
CAP_KEY = "transit_monthly_calls"
DEFAULT_CAP = 2000
MODES = {"transit": "TRANSIT", "walk": "WALK", "drive": "DRIVE"}
# A leg shorter than this is a walk: no one takes the Metro two blocks, and it saves a call.
WALK_ONLY_METERS = 700
BUFFER_MIN = 5                   # "leave by" leaves this much over, as the walking estimate always has
_LAST_ERROR_KEY = "transit_last_error"
ERROR_KEEP_MINUTES = 15          # a refused or failed call is not asked again for this long


class RoutesError(RuntimeError):
    """Google refused or could not be reached. Never carries the key."""


def api_key() -> str:
    return (os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _setting(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _put(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))
    conn.commit()


def _cap(conn: sqlite3.Connection) -> int:
    try:
        return max(0, int(_setting(conn, CAP_KEY) or DEFAULT_CAP))
    except ValueError:
        return DEFAULT_CAP


def _calls_key(now: datetime) -> str:
    return "transit_calls:" + now.strftime("%Y-%m")


def usage(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or _now()
    calls = int(_setting(conn, _calls_key(now)) or 0)
    return {"month": now.strftime("%Y-%m"), "calls": calls, "cap": _cap(conn),
            "last_error": _setting(conn, _LAST_ERROR_KEY) or None}


def walk(a: Dict[str, float], b: Dict[str, float]) -> Dict[str, Any]:
    meters = distance_m(a["lat"], a["lon"], b["lat"], b["lon"])
    return {"minutes": walk_minutes(meters), "meters": int(round(meters)), "mode": "walk", "source": "estimate"}


def _duration(text: Any) -> Optional[int]:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(text or ""))
    return max(1, int(round(float(m.group(1)) / 60))) if m else None


def _point(p: Dict[str, float]) -> Dict[str, Any]:
    return {"location": {"latLng": {"latitude": p["lat"], "longitude": p["lon"]}}}


def request_body(a: Dict[str, float], b: Dict[str, float], mode: str, depart: Optional[datetime],
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """The Essentials-only request: two points, the mode, and a departure time for transit."""
    body: Dict[str, Any] = {"origin": _point(a), "destination": _point(b), "travelMode": MODES[mode]}
    now = now or _now()
    if mode == "transit" and depart is not None and now - timedelta(days=7) <= depart <= now + timedelta(days=100):
        body["departureTime"] = _stamp(depart)
    if mode == "drive":
        body["routingPreference"] = "TRAFFIC_UNAWARE"
    return body


def ask(a: Dict[str, float], b: Dict[str, float], mode: str, depart: Optional[datetime],
        client: Optional[httpx.Client] = None, now: Optional[datetime] = None) -> Optional[Dict[str, int]]:
    """One computeRoutes call: {minutes, meters}, or None when Google has no such route (no transit there).
    `now` is route()'s, so the departure window is judged on the same clock as the cache and the cap: it
    read the real clock instead, and a test's day stopped getting a departure time once the real date was
    more than a week past it (found by scripts/test-in-the-future.sh, Nov 20)."""
    key = api_key()
    if not key:
        raise RoutesError("not configured")
    owned = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        r = client.post(URL, json=request_body(a, b, mode, depart, now),
                        headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK,
                                 "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        raise RoutesError("Google Routes could not be reached: {}".format(type(exc).__name__))
    finally:
        if owned:
            client.close()
    if r.status_code == 403:
        raise RoutesError("Google refused the key for the Routes API (403): enable the Routes API on the key")
    if r.status_code >= 400:
        raise RoutesError("Google Routes answered {}".format(r.status_code))
    try:
        routes = (r.json() or {}).get("routes") or []
    except ValueError:
        raise RoutesError("Google Routes' answer was not JSON")
    if not routes:
        return None
    minutes = _duration(routes[0].get("duration"))
    if minutes is None:
        return None
    return {"minutes": minutes, "meters": int(routes[0].get("distanceMeters") or 0)}


def _cache_key(a: Dict[str, float], b: Dict[str, float], mode: str, depart: Optional[datetime]) -> str:
    hour = depart.astimezone(timezone.utc).strftime("%Y-%m-%dT%H") if (mode == "transit" and depart) else ""
    return "{}:{:.4f},{:.4f}:{:.4f},{:.4f}:{}".format(mode, a["lat"], a["lon"], b["lat"], b["lon"], hour)


def route(a: Dict[str, float], b: Dict[str, float], mode: str = "transit", depart: Optional[datetime] = None,
          conn: Optional[sqlite3.Connection] = None, client: Optional[httpx.Client] = None,
          now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Google's time for the leg, kept a week; None when not configured, over the cap, refused, or no route."""
    if not configured():
        return None
    now = now or _now()
    own = conn is None
    conn = conn or db.connect()
    try:
        key = _cache_key(a, b, mode, depart)
        row = conn.execute("SELECT minutes, meters, fetched_at FROM transit_cache WHERE key = ?", (key,)).fetchone()
        if row is not None:
            fetched = datetime.strptime(row["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if now - fetched < timedelta(days=KEEP_DAYS):
                if row["minutes"] is None:
                    return None
                return {"minutes": row["minutes"], "meters": row["meters"], "mode": mode, "source": "google"}
        used = usage(conn, now)
        if used["cap"] <= 0:
            return None
        # One statement counts the call against the cap (geocode._take_places_call's way): two legs asked at once
        # cannot both read N and both write N + 1 (review 2026-11-15, #12).
        took = conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, '1') ON CONFLICT(key) DO UPDATE SET "
            "value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) WHERE CAST(value AS INTEGER) < ?",
            (_calls_key(now), used["cap"])).rowcount
        conn.commit()
        if not took:
            return None
        try:
            found = ask(a, b, mode, depart, client, now)
        except RoutesError as exc:
            _put(conn, _LAST_ERROR_KEY, str(exc))
            log.warning("trip transit: %s", exc)
            # Kept as "no answer", stamped so it ages out of the week after ERROR_KEEP_MINUTES: the leg
            # is asked again then, not on every open of the screen meanwhile (each would count to the cap).
            aged = now - timedelta(days=KEEP_DAYS) + timedelta(minutes=ERROR_KEEP_MINUTES)
            conn.execute("INSERT INTO transit_cache (key, minutes, meters, fetched_at) VALUES (?, NULL, NULL, ?) "
                         "ON CONFLICT(key) DO UPDATE SET minutes = NULL, meters = NULL, fetched_at = excluded.fetched_at",
                         (key, _stamp(aged)))
            conn.commit()
            return None
        conn.execute("INSERT INTO transit_cache (key, minutes, meters, fetched_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET minutes = excluded.minutes, meters = excluded.meters, "
                     "fetched_at = excluded.fetched_at",
                     (key, found["minutes"] if found else None, found["meters"] if found else None, _stamp(now)))
        conn.execute("DELETE FROM settings WHERE key = ?", (_LAST_ERROR_KEY,))
        conn.commit()
        return {**found, "mode": mode, "source": "google"} if found else None
    finally:
        if own:
            conn.close()


def _target(stop: Dict[str, Any]) -> Optional[Dict[str, float]]:
    for place in stop.get("places") or []:
        if place.get("lat") is not None and place.get("lon") is not None:
            return {"lat": float(place["lat"]), "lon": float(place["lon"])}
    return None


def leg(a: Dict[str, float], b: Dict[str, float], depart: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None, client: Optional[httpx.Client] = None,
        now: Optional[datetime] = None) -> Dict[str, Any]:
    """A leg as the screen shows it: the walk always, Google's transit time when there is one, and which
    to show (`best`)."""
    on_foot = walk(a, b)
    out: Dict[str, Any] = {"walk": on_foot, "transit": None, "best": on_foot}
    if on_foot["meters"] <= WALK_ONLY_METERS:
        return out
    found = route(a, b, "transit", depart, conn, client, now)
    if found is not None:
        out["transit"] = found
        if found["minutes"] < on_foot["minutes"]:
            out["best"] = found
    return out


def _instant(day: str, minute: int, trip_id: str) -> Optional[datetime]:
    from apps.trip import when

    try:
        on = date.fromisoformat(day)
    except ValueError:
        return None
    local = datetime(on.year, on.month, on.day, tzinfo=when.zone(trip_id)) + timedelta(minutes=minute)
    return local.astimezone(timezone.utc)


def legs(day: str, trip_id: Optional[str] = None, client: Optional[httpx.Client] = None,
         built: Optional[Dict[str, Any]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The legs between one day's stops, in order: each from a stop with a pin to the next with one,
    leaving when the first ends (or an hour after it starts)."""
    from apps.trip import plan

    trip = scope.resolve(trip_id)
    if built is None:
        try:
            on = date.fromisoformat(day)
        except ValueError:
            raise ValueError("day is YYYY-MM-DD")
        built = plan.build(on, trip_id=trip)
    found = next((d for d in built.get("days") or [] if d.get("date") == day), None)
    out: List[Dict[str, Any]] = []
    conn = db.connect()
    try:
        stops = [s for s in (found or {}).get("stops") or [] if _target(s)]
        for first, second in zip(stops, stops[1:]):
            leaves = None
            if first.get("starts") is not None:
                leaves = _instant(day, first.get("ends") or first["starts"] + 60, trip)
            out.append({"from": first["id"], "to": second["id"],
                        **leg(_target(first), _target(second), leaves, conn, client, now)})
        status = usage(conn, now)
    finally:
        conn.close()
    return {"date": day, "configured": configured(), "legs": out,
            "reason": None if configured() else "Transit times are not configured: set GOOGLE_MAPS_API_KEY "
                                                "(with the Routes API enabled) in .env. Showing walking estimates.",
            "error": status["last_error"] if configured() else None}


def leave_by(here: Dict[str, float], stop_id: str, today: Optional[date] = None, trip_id: Optional[str] = None,
             client: Optional[httpx.Client] = None, built: Optional[Dict[str, Any]] = None,
             now: Optional[datetime] = None) -> Dict[str, Any]:
    """When to leave from `here` for a stop today: the faster of a walk and transit, leaving now."""
    from apps.trip import plan, when

    trip = scope.resolve(trip_id)
    today = today or when.now(trip).date()
    built = built if built is not None else plan.build(today, trip_id=trip)
    stop = next((s for d in built.get("days") or [] for s in d.get("stops") or [] if s.get("id") == stop_id), None)
    if stop is None:
        raise LookupError("no such stop in the trip")
    target = _target(stop)
    if target is None:
        raise ValueError("the stop has no pin on the map")
    # Leaving now: the departure goes to Google (transit at this hour) and into the leg's cache key.
    found = leg(here, target, now or _now(), client=client, now=now)
    best = found["best"]
    leave = stop["starts"] - best["minutes"] - BUFFER_MIN if stop.get("starts") is not None else None
    return {"stop_id": stop_id, "configured": configured(), **found, "leave": leave}
