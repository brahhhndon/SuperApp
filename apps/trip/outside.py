"""Two small facts from outside Notion: the weather, and what the trip's money is worth.

Both are read from free, keyless services and kept in the snapshot's own
`settings` table, so a phone opening the plan ten times costs the service
one request: the forecast is read again after three hours, the rate after a
day. Either failing leaves the last copy in place and the plan whole — a
day with no forecast is a day, not an error.

  * **Open-Meteo** (open-meteo.com): hourly temperature and rain chance for
    the apartment's coordinates, sixteen days out. Free for non-commercial
    use under CC-BY 4.0, which asks for attribution; the screen names it.
  * **Frankfurter** (frankfurter.dev): the day's rate from the trip's
    currency to the one prices are shown in (MXN→USD for Mexico City), no key,
    no quota, updated daily; or a rate the trip's row sets by hand, which is
    used instead of the feed.

Both are the trip's own (config.py: its pin, its zone, its currency), kept
under a settings key of that trip's (`scope.setting_key`; Mexico City's keep the
bare names they have always had). Each takes `trip_id`, Mexico City's when none
is named.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from apps.trip import config as trip_config
from apps.trip import db, scope
from core import clock

log = logging.getLogger("trip.outside")

# Mexico City's stay, from Notion's "App guide" page: the default pin (config.py has
# it; a trip's own `home_lat` and `home_lon` replace it). TripMap.jsx carries the same
# pair for the Home marker.
HOME = trip_config.DEFAULT_HOME
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_TTL = timedelta(hours=3)
FX_URL_TEMPLATE = "https://api.frankfurter.dev/v2/rate/{base}/{quote}"
FX_URL = FX_URL_TEMPLATE.format(base="mxn", quote="usd")      # Mexico City's pair
FX_TTL = timedelta(hours=20)
TIMEOUT = 6.0
RAIN_LIKELY = 50               # percent: "rain likely from 3:00pm"
RAIN_POSSIBLE = 30             # percent: "a chance of rain"
DAY_HOURS = range(7, 24)       # the hours a day out covers


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read(conn, key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    try:
        return json.loads(row["value"]) if row else None
    except (TypeError, ValueError):
        return None


def _keep(conn, key: str, value: Dict[str, Any]) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    conn.commit()


def _fresh(kept: Optional[Dict[str, Any]], ttl: timedelta) -> bool:
    try:
        at = datetime.fromisoformat((kept or {})["fetched_at"].replace("Z", "+00:00"))
    except (KeyError, ValueError, AttributeError):
        return False
    return _now() - at < ttl


def _cached(key: str, ttl: timedelta, fetch, force: bool = False, same=None) -> Dict[str, Any]:
    """The kept copy while it is fresh; else fetch, keep, return. A failed
    fetch returns the old copy marked stale, or an empty answer with the
    reason. Nothing here raises — not the service, not the store: a day with
    no forecast is a day, and the digest job that asks must stay clean.
    `same(kept)` says whether the kept copy answers the question asked now (the trip's currency, its pin):
    one fetched for a currency or a place the trip no longer has is not kept, however fresh."""
    kept: Optional[Dict[str, Any]] = None
    try:
        conn = db.connect()
        try:
            kept = _read(conn, key)
            if kept and same is not None and not same(kept):
                kept = None
            if kept and not force and _fresh(kept, ttl):
                return kept
            value = fetch()
            value["fetched_at"] = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
            _keep(conn, key, value)
            return value
        finally:
            conn.close()
    except Exception as exc:                          # noqa: BLE001 — outside data never breaks the plan
        log.warning("trip: %s could not be read (%s: %s)", key, type(exc).__name__, exc)
        if kept:
            return {**kept, "stale": True, "error": str(exc)}
        return {"error": str(exc), "fetched_at": None}


# ── Weather ──────────────────────────────────────────────────────────────────

def _fetch_weather(client: Optional[httpx.Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    cfg = trip_config.get(trip_id)
    params = {
        "latitude": cfg.home[0], "longitude": cfg.home[1],
        "hourly": "temperature_2m,precipitation_probability,precipitation",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": cfg.timezone, "forecast_days": 16,
        # The trip's own units (config.units, chosen on New trip and Edit trip): Mexico City's are °F, as the
        # owner reads them (2026-10-22) and Notion's Trip days are written; a metric trip reads °C.
        "temperature_unit": "fahrenheit" if _unit(cfg) == "F" else "celsius",
    }
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        response = client.get(WEATHER_URL, params=params)
        response.raise_for_status()
        body = response.json()
    finally:
        if own:
            client.close()
    return {**shape_weather(body, _unit(cfg)), "at": _weather_at(cfg)}


def _weather_at(cfg: Any) -> List[Any]:
    """What a forecast was asked for: the pin (to about 100 m) and the zone its hours are on."""
    return [round(float(cfg.home[0]), 3), round(float(cfg.home[1]), 3), cfg.timezone]


def _unit(cfg: Any) -> str:
    """"F" for an imperial trip, "C" for a metric one."""
    return "C" if getattr(cfg, "units", "imperial") == "metric" else "F"


def _weather_key(trip_id: Optional[str] = None) -> str:
    """Where a trip's forecast is kept: one key per unit, so a trip switched to °C never reads back a copy kept in
    °F (the old key, `weather_f`, stays the Fahrenheit one)."""
    unit = _unit(trip_config.get(trip_id))
    return scope.setting_key("weather_f" if unit == "F" else "weather_c", trip_id)


def shape_weather(body: Dict[str, Any], unit: str = "F") -> Dict[str, Any]:
    """Open-Meteo's parallel arrays as one entry per day, hours 07–23."""
    days: Dict[str, Dict[str, Any]] = {}
    daily = body.get("daily") or {}
    for i, day in enumerate(daily.get("time") or []):
        days[day] = {"high": _num(daily.get("temperature_2m_max"), i), "low": _num(daily.get("temperature_2m_min"), i),
                     "rain_max": _num(daily.get("precipitation_probability_max"), i), "hours": []}
    hourly = body.get("hourly") or {}
    for i, stamp in enumerate(hourly.get("time") or []):
        day, _, clock = stamp.partition("T")
        hour = int(clock[:2]) if clock[:2].isdigit() else -1
        if day in days and hour in DAY_HOURS:
            days[day]["hours"].append({"h": hour, "temp": _num(hourly.get("temperature_2m"), i),
                                       "rain": _num(hourly.get("precipitation_probability"), i),
                                       "mm": _num(hourly.get("precipitation"), i)})
    for entry in days.values():
        entry["summary"] = summarize(entry, unit)
    return {"source": "Open-Meteo", "unit": unit, "days": days}


def _num(values, i):
    try:
        v = values[i]
        return round(float(v), 1) if v is not None else None
    except (TypeError, IndexError, ValueError):
        return None


def summarize(entry: Dict[str, Any], unit: str = "F") -> str:
    """'81°F / 54°F · rain likely from 3:00pm' — the line a day header carries (°C on a metric trip)."""
    parts = []
    if entry.get("high") is not None and entry.get("low") is not None:
        parts.append("{h}°{u} / {l}°{u}".format(h=round(entry["high"]), l=round(entry["low"]), u=unit))
    hours = entry.get("hours") or []
    likely = next((h for h in hours if (h.get("rain") or 0) >= RAIN_LIKELY), None)
    if likely:
        parts.append("rain likely from {}".format(clock.twelve(likely["h"])))
    elif any((h.get("rain") or 0) >= RAIN_POSSIBLE for h in hours):
        parts.append("a chance of rain")
    elif hours:
        parts.append("dry")
    return " · ".join(parts)


def forecast(force: bool = False, client: Optional[httpx.Client] = None,
             trip_id: Optional[str] = None) -> Dict[str, Any]:
    # Its own key since the switch to °F: a copy kept in °C must never be
    # read back as Fahrenheit. And one per trip, since each has its own pin.
    return _cached(_weather_key(trip_id), WEATHER_TTL,
                   lambda: _fetch_weather(client, trip_id), force,
                   same=lambda kept: kept.get("at") == _weather_at(trip_config.get(trip_id)))


def weather_for(day_iso: str, trip_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One day's entry from the kept forecast, never fetching: for the digest."""
    try:
        conn = db.connect()
        try:
            kept = _read(conn, _weather_key(trip_id)) or {}
        finally:
            conn.close()
    except Exception:                                 # noqa: BLE001 — see _cached
        return None
    return (kept.get("days") or {}).get(day_iso)


# ── The trip's money ─────────────────────────────────────────────────────────

def _fetch_rate(client: Optional[httpx.Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    cfg = trip_config.get(trip_id)
    base, quote = cfg.currency, cfg.fx_quote
    if base == quote:                               # prices already in the currency they are shown in
        return {"source": "Same currency", "base": base, "quote": quote, "rate": 1.0, "date": None}
    if cfg.fx_rate:                                 # set by hand on the trip's row: no feed to ask
        return {"source": "Set by hand", "base": base, "quote": quote, "rate": cfg.fx_rate, "date": None}
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        response = client.get(FX_URL_TEMPLATE.format(base=base.lower(), quote=quote.lower()))
        response.raise_for_status()
        body = response.json()
    finally:
        if own:
            client.close()
    rate = float(body["rate"])
    low, high = trip_config.FX_RANGES.get(base, (0.0, float("inf")))
    if not low < rate < high:                       # a peso is cents, not dollars; a wild value is a wrong feed
        raise ValueError("{}→{} rate {} is not credible".format(base, quote, rate))
    return {"source": "Frankfurter", "base": base, "quote": quote, "rate": rate, "date": body.get("date")}


def rate(force: bool = False, client: Optional[httpx.Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    cfg = trip_config.get(trip_id)

    def same(kept: Dict[str, Any]) -> bool:
        if (kept.get("base"), kept.get("quote")) != (cfg.currency, cfg.fx_quote):
            return False
        # A rate set by hand on the row is the answer as soon as it is there, or changed.
        return not cfg.fx_rate or kept.get("rate") == cfg.fx_rate

    return _cached(scope.setting_key("fx", trip_id), FX_TTL, lambda: _fetch_rate(client, trip_id), force, same=same)
