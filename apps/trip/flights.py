"""Flight status from FlightAware AeroAPI: gate, delay and cancellation, told to the phone on change.

**Off until configured.** Nothing is asked without `AEROAPI_KEY` (a Personal-tier key from
flightaware.com/aeroapi/portal); every screen says "not configured" until then.

**What it costs, from FlightAware's own pages** (verified 2026-11-14,
flightaware.com/commercial/aeroapi and the AeroAPI OpenAPI spec 4.17.1):

* `GET https://aeroapi.flightaware.com/aeroapi/flights/{ident}`, the key in the `x-apikey` header.
* $0.005 per *result set*, a set being one page of up to 15 records; every call here sends
  `max_pages=1`, so a call costs one set: half a cent.
* The Personal tier has no monthly minimum and its query fees are free up to $5 a month.
* `start`/`end` compare against `scheduled_out` and may reach 10 days back and 2 days ahead, which
  is why nothing is asked beyond HORIZON_HOURS.

**How sparingly.** A flight leaving in the next 48 hours is asked about at 24, 6 and 3 hours before
it, then every 30 minutes until it leaves (by its estimated time once one is known): about ten calls,
five cents, a flight. A monthly budget (the `flight_budget_cents` setting, $4.00 by default, inside
the $5 free credit) stops the polls when this month's calls reach it, and the screen says so.

**Which flights.** A flight booking on a trip (bookings.py: attached or in the itinerary), and a
stop whose name is a flight with its number ("Flight AM 401 JFK → MEX") on a trip in progress or
starting within two days.

**Who is told.** A change of gate, a delay that moves the departure by 15 minutes or more, and a
cancellation: to the owner always, and to the partner only when the trip is one she can see (the
alerts' rule, alerts.py). A delay moves the flight's calendar event (calendar_sync.py), so its
three-hour alert rings three hours before the *estimated* departure.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

from apps.trip import db, scope

log = logging.getLogger("trip.flights")

API = "https://aeroapi.flightaware.com/aeroapi"
TIMEOUT = 10.0
CENTS_PER_CALL = 0.5               # $0.005 per result set, and max_pages=1 is one set
DEFAULT_BUDGET_CENTS = 400         # $4.00: inside the Personal tier's $5 free credit
BUDGET_KEY = "flight_budget_cents"
HORIZON_HOURS = 48
CHECKPOINT_HOURS = (24, 6, 3)
LAST_EVERY_MINUTES = 30
MAX_POLLS = 16                     # per flight, however late it runs
DELAY_TELL_MINUTES = 15
EVERY = 5                          # minutes between job runs (jobs.py)
_IDENT = re.compile(r"\b([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{1,4})\b")
# What a flight number from an email may be before it goes into AeroAPI's path: an airline's two-letter
# (IATA) or three-letter (ICAO) code, one to four digits, an optional suffix letter. Anything else (a tab,
# a slash, "../") is not asked about at all (review 2026-11-15, #5).
VALID_IDENT = re.compile(r"[A-Z0-9]{2,3}\d{1,4}[A-Z]?")
# A booking and a hand-written stop for the same flight within this of each other are one flight.
SAME_FLIGHT_HOURS = 3


class FlightError(RuntimeError):
    """AeroAPI refused or could not be reached. Never carries the key."""


def api_key() -> str:
    return (os.environ.get("AEROAPI_KEY") or "").strip()


def configured() -> Dict[str, Any]:
    if not api_key():
        return {"ok": False, "reason": "Flight status is not configured: set AEROAPI_KEY in .env."}
    return {"ok": True, "reason": ""}


def _utc(text: Any) -> Optional[datetime]:
    if not text:
        return None
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── The budget ───────────────────────────────────────────────────────────────

def _setting(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def budget_cents(conn: sqlite3.Connection) -> int:
    try:
        return max(0, int(_setting(conn, BUDGET_KEY) or DEFAULT_BUDGET_CENTS))
    except ValueError:
        return DEFAULT_BUDGET_CENTS


def set_budget(cents: Any) -> Dict[str, Any]:
    try:
        value = int(cents)
    except (TypeError, ValueError):
        raise ValueError("the budget is a whole number of cents")
    if not 0 <= value <= 10000:
        raise ValueError("the budget is from 0 to 10000 cents ($100) a month")
    conn = db.connect()
    try:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = "
                     "excluded.value", (BUDGET_KEY, str(value)))
        conn.commit()
        return spend(conn)
    finally:
        conn.close()


def spend(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Dict[str, Any]:
    month = (now or datetime.now(timezone.utc)).strftime("%Y-%m")
    row = conn.execute("SELECT COALESCE(SUM(cents), 0) AS c, COUNT(*) AS n FROM flight_calls WHERE month = ?",
                       (month,)).fetchone()
    budget = budget_cents(conn)
    return {"month": month, "spent_cents": round(row["c"], 2), "calls": row["n"], "budget_cents": budget,
            "left_calls": max(0, int((budget - row["c"]) // CENTS_PER_CALL)), "cents_per_call": CENTS_PER_CALL}


def _record_call(conn: sqlite3.Connection, ident: str, ok: bool, now: datetime, pages: int = 1) -> None:
    conn.execute("INSERT INTO flight_calls (at, month, ident, cents, ok) VALUES (?, ?, ?, ?, ?)",
                 (_stamp(now), now.strftime("%Y-%m"), ident, CENTS_PER_CALL * max(1, pages), 1 if ok else 0))
    conn.commit()


# ── AeroAPI ──────────────────────────────────────────────────────────────────

def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)


def fetch(ident: str, departs: datetime, client: Optional[httpx.Client] = None,
          now: Optional[datetime] = None, hours: int = 12) -> Tuple[List[Dict[str, Any]], int]:
    """The flights AeroAPI has for `ident` scheduled within `hours` of `departs`: (flights, pages billed)."""
    key = api_key()
    if not key:
        raise FlightError("not configured")
    if not VALID_IDENT.fullmatch(ident or ""):
        raise ValueError("not a flight number: {!r}".format(ident))
    now = now or datetime.now(timezone.utc)
    start = max(departs - timedelta(hours=hours), now - timedelta(days=9))
    end = min(departs + timedelta(hours=hours), now + timedelta(days=2))
    params = {"ident_type": "designator", "start": _stamp(start), "end": _stamp(end), "max_pages": 1}
    owned = client is None
    client = client or _client()
    try:
        r = client.get("{}/flights/{}".format(API, ident), params=params,
                       headers={"x-apikey": key, "Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise FlightError("FlightAware could not be reached: {}".format(type(exc).__name__))
    finally:
        if owned:
            client.close()
    if r.status_code == 401:
        raise FlightError("FlightAware refused the key (401): check AEROAPI_KEY")
    if r.status_code == 429:
        raise FlightError("FlightAware says too many requests (429)")
    if r.status_code >= 400:
        raise FlightError("FlightAware answered {}".format(r.status_code))
    try:
        body = r.json()
    except ValueError:
        raise FlightError("FlightAware's answer was not JSON")
    if not isinstance(body, dict):
        raise FlightError("FlightAware's answer was not the expected object")
    flights = body.get("flights")
    try:
        pages = max(1, int(body.get("num_pages") or 1))
    except (TypeError, ValueError):
        pages = 1
    return [f for f in (flights if isinstance(flights, list) else []) if isinstance(f, dict)], pages


KEPT = ("fa_flight_id", "status", "cancelled", "diverted", "gate_origin", "terminal_origin", "gate_destination",
        "terminal_destination", "scheduled_out", "estimated_out", "actual_out", "scheduled_off", "estimated_off",
        "departure_delay", "scheduled_in", "estimated_in")


def _wall(when: datetime, zone_name: Any) -> Optional[datetime]:
    """`when` as a naive wall clock in `zone_name`; None for a zone the tz database does not have."""
    try:
        from zoneinfo import ZoneInfo

        return when.astimezone(ZoneInfo(str(zone_name))).replace(tzinfo=None)
    except Exception:                                 # noqa: BLE001 — no zone: this candidate cannot be matched
        return None


def pick(flights: List[Dict[str, Any]], departs: datetime, origin: str = "",
         local: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The one of `flights` that is ours: from our airport when we know it, the nearest scheduled
    departure to ours, within 12 hours. With `local` (the booking's wall clock at an airport whose zone is
    not known here), the nearest by that wall clock in each candidate's own origin zone, within two hours."""
    best, gap = None, None
    try:
        naive = datetime.strptime(local[:16], "%Y-%m-%dT%H:%M") if local else None
    except ValueError:
        naive = None
    # Only an airport code is compared: a model-read "New York" would refuse every candidate.
    code_of_ours = origin.upper() if origin and re.fullmatch(r"[A-Za-z]{3}", origin) else ""
    for f in flights:
        if not isinstance(f.get("origin") or {}, dict):
            continue
        if code_of_ours:
            code = ((f.get("origin") or {}).get("code_iata") or (f.get("origin") or {}).get("code") or "").upper()
            if code and code != code_of_ours:
                continue
        sched = _utc(f.get("scheduled_out") or f.get("scheduled_off"))
        if sched is None:
            continue
        if naive is not None:
            wall = _wall(sched, (f.get("origin") or {}).get("timezone"))
            if wall is None:
                continue
            diff, most = abs((wall - naive).total_seconds()), 2 * 3600
        else:
            diff, most = abs((sched - departs).total_seconds()), 12 * 3600
        if diff <= most and (gap is None or diff < gap):
            best, gap = f, diff
    if best is None:
        return None
    kept = {k: best.get(k) for k in KEPT}
    kept["origin"] = (best.get("origin") or {}).get("code_iata") or (best.get("origin") or {}).get("code")
    kept["destination"] = (best.get("destination") or {}).get("code_iata") or (best.get("destination") or {}).get("code")
    kept["origin_tz"] = (best.get("origin") or {}).get("timezone")
    return kept


def departure(data: Optional[Dict[str, Any]]) -> Optional[datetime]:
    """When the flight leaves as now best known: actual, else estimated, else scheduled (gate, else runway)."""
    data = data or {}
    for k in ("actual_out", "estimated_out", "scheduled_out", "actual_off", "estimated_off", "scheduled_off"):
        when = _utc(data.get(k))
        if when is not None:
            return when
    return None


# ── Which flights, and when each is asked about ──────────────────────────────

def ident_of(text: str) -> str:
    """"Flight AM 401 JFK → MEX" → "AM401"; '' when the name holds no flight number."""
    m = _IDENT.search(text or "")
    return (m.group(1) + m.group(2)) if m else ""


def _instant(local: str, trip_id: str, origin: str = "") -> Optional[datetime]:
    """A wall clock as an instant. A booking's `departs` is the clock at the airport it leaves from, so it
    is read in that airport's zone (airports.py); only an airport not listed falls back to the trip's.
    A stop's clock is the trip's own (plan.py reads Notion's instant into the trip's zone): no origin."""
    from apps.trip import airports, when

    try:
        naive = datetime.strptime(local[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return naive.replace(tzinfo=airports.zone(origin) or when.zone(trip_id)).astimezone(timezone.utc)


def tracked(conn: sqlite3.Connection, now: datetime, plans: Optional[Dict[str, Dict[str, Any]]] = None
            ) -> List[Dict[str, Any]]:
    """Every flight to keep an eye on, with its key, trip, ident, departure, origin and stop."""
    out: List[Dict[str, Any]] = []
    linked_stops = set()
    from apps.trip import creation

    trashed = creation.trashed_ids(conn)            # a trashed trip's flights are neither asked about nor told
    for r in conn.execute("SELECT * FROM bookings WHERE kind = 'flight' AND trip_id IS NOT NULL "
                          "AND state IN ('attached', 'added')").fetchall():
        if r["trip_id"] in trashed:
            continue
        fields = json.loads(r["fields_json"] or "{}")
        # A booking's stop is never tracked by its name as well, whatever became of the booking: a cancelled
        # flight was still asked about, under the name on its stop (review 2026-12-24).
        if r["stop_id"]:
            linked_stops.add(r["stop_id"])
        if fields.get("status") == "cancelled":
            continue
        ident = (fields.get("flight_number") or "").replace(" ", "").upper()
        if not VALID_IDENT.fullmatch(ident):
            continue
        departs = _utc(fields.get("departs_utc")) or _instant(fields.get("departs") or "", r["trip_id"],
                                                              fields.get("from") or "")
        if departs is None:
            continue
        from apps.trip import airports

        # The wall clock of an airport not listed is not guessed into an instant: AeroAPI's answer, searched a
        # day either side, says which flight it is by its own zone (review 2026-11-15, #11).
        guessed = not _utc(fields.get("departs_utc")) and airports.zone(fields.get("from")) is None
        out.append({"key": "b:{}".format(r["id"]), "trip_id": r["trip_id"], "ident": ident, "departs": departs,
                    "origin": fields.get("from") or "", "to": fields.get("to") or "", "stop_id": r["stop_id"],
                    "booking_id": r["id"], "local": (fields.get("departs") or "")[:16] if guessed else None})
    # A flight replaced by a newer booking before its stop was handed over (bookings.py) still names its stop.
    linked_stops.update(r["stop_id"] for r in conn.execute(
        "SELECT stop_id FROM bookings WHERE kind = 'flight' AND how = 'replaced' AND stop_id IS NOT NULL"))
    for trip_id, built in (plans or {}).items():
        for day in built.get("days") or []:
            for stop in day.get("stops") or []:
                name = stop.get("name") or ""
                if not name.lower().startswith("flight") or stop["id"] in linked_stops:
                    continue
                ident = ident_of(name)
                if not ident or stop.get("starts") is None or not re.match(r"\d{4}-", str(day.get("date"))):
                    continue
                local = "{}T{:02d}:{:02d}".format(day["date"], stop["starts"] // 60, stop["starts"] % 60)
                departs = _instant(local, trip_id)
                if departs is None:
                    continue
                booked = next((b for b in out if b["key"].startswith("b:") and b["trip_id"] == trip_id
                               and b["ident"] == ident
                               and abs((b["departs"] - departs).total_seconds()) <= SAME_FLIGHT_HOURS * 3600), None)
                if booked is not None:
                    # The confirmation email's booking and the stop he typed for the same flight are one flight:
                    # asked about once and told once (review 2026-11-15, #4). The booking takes the stop, so the
                    # flight's calendar event still follows a delay.
                    if not booked["stop_id"]:
                        booked["stop_id"] = stop["id"]
                    booked["also_key"] = "s:{}".format(stop["id"])
                    continue
                codes = re.findall(r"\b[A-Z]{3}\b", name)
                out.append({"key": "s:{}".format(stop["id"]), "trip_id": trip_id, "ident": ident, "departs": departs,
                            "origin": codes[0] if codes else "", "to": codes[1] if len(codes) > 1 else "",
                            "stop_id": stop["id"], "booking_id": None})
    return out


def checkpoints(departs: datetime) -> List[datetime]:
    """When a flight leaving at `departs` is asked about: 24, 6 and 3 hours out, then every 30 minutes to it."""
    times = [departs - timedelta(hours=h) for h in CHECKPOINT_HOURS]
    minute = CHECKPOINT_HOURS[-1] * 60 - LAST_EVERY_MINUTES
    while minute >= 0:
        times.append(departs - timedelta(minutes=minute))
        minute -= LAST_EVERY_MINUTES
    return sorted(times)


def due(departs: datetime, polled_at: Optional[datetime], now: datetime, polls: int = 0) -> bool:
    """Whether a poll is due now: inside the 48 hours, not past departure, the last checkpoint passed has
    not been asked about yet, and the flight's poll count is under its cap."""
    if polls >= MAX_POLLS or now > departs + timedelta(minutes=LAST_EVERY_MINUTES):
        return False
    if now < departs - timedelta(hours=HORIZON_HOURS):
        return False
    passed = [t for t in checkpoints(departs) if t <= now]
    if not passed:
        # Inside the 48 hours but before the first checkpoint: one look the first time it is seen.
        return polled_at is None
    return polled_at is None or polled_at < passed[-1]


# ── What changed, said once ──────────────────────────────────────────────────

def _clock(when: datetime, zone_name: Optional[str]) -> str:
    from core import clock

    try:
        from zoneinfo import ZoneInfo

        local = when.astimezone(ZoneInfo(zone_name)) if zone_name else when
    except Exception:                                 # noqa: BLE001 — an unknown zone: UTC is still a time
        local = when
    return clock.at(local)


def _span(minutes: int) -> str:
    h, m = divmod(abs(minutes), 60)
    return ("{}h {}m".format(h, m) if m else "{}h".format(h)) if h else "{}m".format(m)


def changes(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> List[str]:
    """The lines worth a push between two answers. The first answer tells only what is already wrong."""
    lines: List[str] = []
    if new.get("cancelled") and not (old or {}).get("cancelled"):
        return ["Cancelled"]
    if new.get("diverted") and not (old or {}).get("diverted"):
        lines.append("Diverted")
    sched = _utc(new.get("scheduled_out") or new.get("scheduled_off"))
    est_new = _utc(new.get("estimated_out") or new.get("estimated_off"))
    est_old = _utc((old or {}).get("estimated_out") or (old or {}).get("estimated_off")) or sched
    if est_new and sched and est_old:
        moved = abs((est_new - est_old).total_seconds()) / 60
        late = round((est_new - sched).total_seconds() / 60)
        if moved >= DELAY_TELL_MINUTES or (old is None and late >= DELAY_TELL_MINUTES):
            when = _clock(est_new, new.get("origin_tz"))
            if late >= DELAY_TELL_MINUTES:
                lines.append("Delayed {}: now departs {}".format(_span(late), when))
            elif late <= -DELAY_TELL_MINUTES:
                lines.append("Early: now departs {}".format(when))
            else:
                lines.append("Back on time: departs {}".format(when))
    gate, was = new.get("gate_origin"), (old or {}).get("gate_origin")
    if old is not None and gate and gate != was:
        terminal = new.get("terminal_origin")
        lines.append("Gate {}{}".format(gate, " (terminal {})".format(terminal) if terminal else "")
                     + (", was {}".format(was) if was else ""))
    return lines


def _tell(flight: Dict[str, Any], lines: List[str], data: Dict[str, Any], private: bool) -> Dict[str, Any]:
    from apps.trip import trips
    from core import push

    route = " → ".join(p for p in (flight.get("origin") or data.get("origin"), flight.get("to") or
                                   data.get("destination")) if p)
    title_ = "{}{}: {}".format(flight["ident"], " " + route if route else "", lines[0])
    body = "; ".join(lines[1:]) or (data.get("status") or "")
    digest = hashlib.sha1(json.dumps(lines, sort_keys=True).encode()).hexdigest()[:12]
    # Once per poll that found the change (changes() says each transition once), not once per wording: a
    # flight that comes back to a state it was in before is told again (review 2026-11-15, #3).
    once = "flight:{}:{}:{}".format(flight["key"], flight.get("polled") or "", digest)
    # A private trip's flight is the owner's phones' alone (alerts.py's rule); otherwise both of theirs.
    return push.send(title_, body, url=trips.link(flight["trip_id"], "book"), tag="trip-flight-" + flight["key"],
                     once=once, kind="trip", person=push.OWNER if private else None)


# ── The job ──────────────────────────────────────────────────────────────────

def _plans(now: datetime) -> Dict[str, Dict[str, Any]]:
    """The plans of the trips in progress or starting within two days, for their flight stops."""
    from apps.trip import plan, trips, when

    out: Dict[str, Dict[str, Any]] = {}
    try:
        ids = trips.active(2)
    except Exception:                                 # noqa: BLE001 — no trips: no stops to read
        return out
    for trip_id in ids:
        try:
            out[trip_id] = plan.build(when.now(trip_id).date(), trip_id=trip_id)
        except Exception as exc:                      # noqa: BLE001 — one trip's plan never stops another's flights
            log.warning("trip flights: the plan of %s could not be read: %s", trip_id, exc)
    return out


def run_once(now: Optional[datetime] = None, client: Optional[httpx.Client] = None,
             plans: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    from apps.trip import trips

    if not configured()["ok"]:
        return "not configured"
    now = now or datetime.now(timezone.utc)
    conn = db.connect()
    try:
        flights = tracked(conn, now, plans if plans is not None else _plans(now))
        asked, told, skipped, failed = [], [], [], []
        moved_trips = set()
        for f in flights:
            if f.get("also_key"):
                # A stop tracked on its own before its booking took it: its row would list the flight twice.
                conn.execute("DELETE FROM flight_status WHERE key = ?", (f["also_key"],))
                conn.commit()
            row = conn.execute("SELECT * FROM flight_status WHERE key = ?", (f["key"],)).fetchone()
            old = json.loads(row["data_json"]) if row and row["data_json"] else None
            best = departure(old) or f["departs"]
            later = max(best, f["departs"])
            if not due(later, _utc(row["polled_at"]) if row else None, now, row["polls"] if row else 0):
                continue
            left = spend(conn, now)
            if left["spent_cents"] + CENTS_PER_CALL > left["budget_cents"]:
                skipped.append(f["ident"])
                continue
            recorded = False
            try:
                found, pages = fetch(f["ident"], f["departs"], client, now, hours=24 if f.get("local") else 12)
                _record_call(conn, f["ident"], True, now, pages)
                recorded = True
                data = pick(found, f["departs"], f["origin"], f.get("local"))
            except Exception as exc:                  # noqa: BLE001 — one flight's failure never stops the rest
                # Any failure, not only FlightAware's: counted against the budget and kept, so the same call is
                # not repeated every five minutes uncounted, and the flights after it are still asked about.
                if not recorded:
                    _record_call(conn, f["ident"], False, now)
                _save(conn, f, row, old, now, error=str(exc) if isinstance(exc, FlightError)
                      else "the answer could not be read ({})".format(type(exc).__name__))
                failed.append("{}: {}".format(f["ident"], exc if isinstance(exc, FlightError) else type(exc).__name__))
                continue
            asked.append(f["ident"])
            if data is None:
                _save(conn, f, row, old, now, error="FlightAware has no {} near that time".format(f["ident"]))
                continue
            lines = changes(old, data)
            kept = data
            if lines:
                result = _tell({**f, "polled": _stamp(now)}, lines, data, trips.is_private(f["trip_id"], conn))
                if result.get("sent") or result.get("skipped"):
                    told.append("{}: {}".format(f["ident"], lines[0]))
                else:
                    # Not delivered to any phone: the old answer is kept, so the next poll finds the change again
                    # and tells it then, instead of comparing against what nobody heard.
                    kept = old
                    failed.append("{}: the push did not go out".format(f["ident"]))
            _save(conn, f, row, kept, now, changed=bool(lines) and kept is data)
            if lines and kept is data and f.get("stop_id") and (
                    departure(data) != departure(old) or bool(data.get("cancelled")) != bool((old or {}).get("cancelled"))):
                moved_trips.add(f["trip_id"])
    finally:
        conn.close()
    for trip_id in moved_trips:
        try:
            from apps.trip import calendar_sync

            calendar_sync.after_sync(trip_id)
        except Exception as exc:                      # noqa: BLE001 — the status itself was kept
            log.warning("trip flights: the calendar did not follow: %s", exc)
    if failed and not asked:
        raise FlightError("; ".join(failed))
    parts = []
    if asked:
        parts.append("asked about " + ", ".join(asked))
    if told:
        parts.append("told: " + "; ".join(told))
    if skipped:
        parts.append("over this month's budget: " + ", ".join(skipped))
    if failed:
        parts.append("failed: " + "; ".join(failed))
    return " | ".join(parts) or "nothing due"


def _save(conn: sqlite3.Connection, f: Dict[str, Any], row: Optional[sqlite3.Row], data: Optional[Dict[str, Any]],
          now: datetime, changed: bool = False, error: str = "") -> None:
    conn.execute(
        "INSERT INTO flight_status (key, trip_id, ident, departs_at, stop_id, booking_id, data_json, polls, polled_at, "
        "changed_at, error) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
        "trip_id = excluded.trip_id, ident = excluded.ident, departs_at = excluded.departs_at, "
        "stop_id = excluded.stop_id, booking_id = excluded.booking_id, data_json = excluded.data_json, "
        "polls = flight_status.polls + 1, polled_at = excluded.polled_at, "
        "changed_at = COALESCE(excluded.changed_at, flight_status.changed_at), error = excluded.error",
        (f["key"], f["trip_id"], f["ident"], _stamp(f["departs"]), f.get("stop_id"), f.get("booking_id"),
         json.dumps(data, sort_keys=True) if data is not None else None, _stamp(now),
         _stamp(now) if changed else None, error or None))
    conn.commit()


def run_job() -> str:
    return run_once()


# ── Reading ──────────────────────────────────────────────────────────────────

def estimates(trip_id: Optional[str], conn: Optional[sqlite3.Connection] = None) -> Dict[str, datetime]:
    """stop id → the estimated departure, for each of the trip's flight stops that AeroAPI says leaves
    five minutes or more from its schedule, or (a booking's) from the time the booking has: a schedule the
    airline changed without an email. calendar_sync moves the event there, and alerts.py the phone's."""
    own = conn is None
    try:
        conn = conn or db.connect()
        rows = conn.execute("SELECT stop_id, booking_id, departs_at, data_json FROM flight_status WHERE trip_id = ? AND stop_id IS NOT NULL",
                            (scope.resolve(trip_id),)).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        if own and conn is not None:
            conn.close()
    out: Dict[str, datetime] = {}
    for r in rows:
        data = json.loads(r["data_json"] or "null") or {}
        if data.get("cancelled"):
            continue
        sched = _utc(data.get("scheduled_out") or data.get("scheduled_off"))
        best = departure(data)
        expected = [sched, _utc(r["departs_at"]) if r["booking_id"] else None]
        if best and any(e and abs((best - e).total_seconds()) >= 5 * 60 for e in expected):
            out[r["stop_id"]] = best
    return out


def cancelled_stops(trip_id: Optional[str]) -> Set[str]:
    """The trip's flight stops whose flight FlightAware says is cancelled: nothing to be at."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT stop_id, data_json FROM flight_status WHERE trip_id = ? AND stop_id IS NOT NULL",
                            (scope.resolve(trip_id),)).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    return {r["stop_id"] for r in rows if (json.loads(r["data_json"] or "null") or {}).get("cancelled")}


def for_trip(trip_id: Optional[str], owner: bool = True, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The trip's tracked flights as the screen shows them. The budget is the owner's to see."""
    trip = scope.resolve(trip_id)
    now = now or datetime.now(timezone.utc)
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM flight_status WHERE trip_id = ? ORDER BY departs_at", (trip,)).fetchall()
        flights = []
        for r in rows:
            data = json.loads(r["data_json"] or "null") or {}
            sched = _utc(data.get("scheduled_out") or data.get("scheduled_off")) or _utc(r["departs_at"])
            best = departure(data) or sched
            delay = round((best - sched).total_seconds() / 60) if best and sched else 0
            flights.append({
                "key": r["key"], "ident": r["ident"], "stop_id": r["stop_id"], "booking_id": r["booking_id"],
                "status": data.get("status") or "", "cancelled": bool(data.get("cancelled")),
                "gate": data.get("gate_origin"), "terminal": data.get("terminal_origin"),
                "scheduled": _stamp(sched) if sched else None, "estimated": _stamp(best) if best else None,
                "delay_min": delay, "origin": data.get("origin"), "destination": data.get("destination"),
                "origin_tz": data.get("origin_tz"), "checked_at": r["polled_at"], "error": r["error"],
                "departed": bool(data.get("actual_out") or data.get("actual_off")),
            })
        out: Dict[str, Any] = {"configured": configured()["ok"], "flights": flights}
        if not out["configured"]:
            out["reason"] = configured()["reason"]
        if owner:
            out["budget"] = spend(conn, now)
        return out
    finally:
        conn.close()
