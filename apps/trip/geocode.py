"""Finding a place for a new trip (the owner, 2026-11-11: a new trip is a line of text and two dates).

The new-trip form asks for where. This reads Open-Meteo's geocoding service (open-meteo.com, free,
no key, CC-BY 4.0 like the weather) and answers what the trip needs of a place: its name and
country, its map pin, its time zone and its currency, so the form fills three chips the owner can
still change. The browser never calls the service: the server does, and what it answers is kept
a day, so the same city typed twice is one request.

The currency is not in the service's answer. It comes from a small table of country to ISO code
below; a country not in it answers no currency, and the form asks for one (a new trip must not
read as pesos, creation.py refuses a missing one).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import httpx

log = logging.getLogger("trip.geocode")

URL = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT = 8.0
KEEP_SECONDS = 24 * 60 * 60
MAX_RESULTS = 6
MAX_QUERY = 120

# Euro countries, and the others a trip is likely to go to. A country missing here answers None.
_EURO = ("AT BE CY DE EE ES FI FR GR HR IE IT LT LU LV MT NL PT SI SK AD MC SM VA ME XK").split()
CURRENCY: Dict[str, str] = {code: "EUR" for code in _EURO}
CURRENCY.update({
    "US": "USD", "PR": "USD", "EC": "USD", "SV": "USD", "PA": "PAB", "CA": "CAD", "MX": "MXN",
    "GB": "GBP", "IE": "EUR", "CH": "CHF", "LI": "CHF", "NO": "NOK", "SE": "SEK", "DK": "DKK", "IS": "ISK",
    "PL": "PLN", "CZ": "CZK", "HU": "HUF", "RO": "RON", "BG": "BGN", "RS": "RSD", "TR": "TRY", "UA": "UAH",
    "JP": "JPY", "KR": "KRW", "CN": "CNY", "HK": "HKD", "TW": "TWD", "SG": "SGD", "MY": "MYR", "TH": "THB",
    "VN": "VND", "ID": "IDR", "PH": "PHP", "IN": "INR", "LK": "LKR", "NP": "NPR", "AE": "AED", "QA": "QAR",
    "SA": "SAR", "IL": "ILS", "JO": "JOD", "EG": "EGP", "MA": "MAD", "TN": "TND", "ZA": "ZAR", "KE": "KES",
    "TZ": "TZS", "ET": "ETB", "NG": "NGN", "GH": "GHS", "AU": "AUD", "NZ": "NZD", "FJ": "FJD",
    "BR": "BRL", "AR": "ARS", "CL": "CLP", "CO": "COP", "PE": "PEN", "UY": "UYU", "CR": "CRC", "GT": "GTQ",
    "DO": "DOP", "JM": "JMD", "BS": "BSD", "CU": "CUP", "BZ": "BZD",
})

# A shared HTTP client is not kept: a call makes its own and closes it, as outside.py does.
_cache: Dict[str, Any] = {}
_lock = threading.Lock()


class Unavailable(RuntimeError):
    """The geocoding service could not be read: a 502, said plainly."""


def currency_of(country_code: Optional[str]) -> Optional[str]:
    return CURRENCY.get((country_code or "").upper())


def _clean(query: Any) -> str:
    if not isinstance(query, str):
        return ""
    return " ".join(query.split())[:MAX_QUERY]


def _shape(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One of the service's results as the form uses it, or None when it lacks a pin or a zone."""
    try:
        lat, lon = float(row["latitude"]), float(row["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    zone = row.get("timezone")
    if not zone:
        return None
    code = (row.get("country_code") or "").upper() or None
    label = ", ".join(x for x in (row.get("name"), row.get("admin1") if row.get("admin1") != row.get("name") else None,
                                  row.get("country")) if x)
    return {"name": row.get("name") or "", "label": label, "region": row.get("admin1") or None,
            "country": row.get("country") or None, "country_code": code, "lat": lat, "lon": lon,
            "timezone": zone, "currency": currency_of(code)}


def search(query: Any, client: Optional[httpx.Client] = None, now: Callable[[], float] = time.time) -> List[Dict[str, Any]]:
    """Up to six places matching `query`, best first: [{name, label, region, country, country_code,
    lat, lon, timezone, currency}]. A query under two letters answers nothing without asking."""
    text = _clean(query)
    if len(text) < 2:
        return []
    key = text.lower()
    with _lock:
        hit = _cache.get(key)
        if hit and now() - hit[0] < KEEP_SECONDS:
            return hit[1]
    owned = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        reply = client.get(URL, params={"name": text, "count": MAX_RESULTS, "language": "en", "format": "json"})
        if reply.status_code != 200:
            raise Unavailable("The place search answered {}.".format(reply.status_code))
        found = reply.json().get("results") or []
    except httpx.HTTPError as exc:
        log.warning("trip: place search failed: %s", exc)
        raise Unavailable("The place search could not be reached.")
    except ValueError:
        raise Unavailable("The place search answered something unreadable.")
    finally:
        if owned:
            client.close()
    out = [shaped for shaped in (_shape(r) for r in found if isinstance(r, dict)) if shaped][:MAX_RESULTS]
    with _lock:
        if len(_cache) > 200:
            _cache.clear()
        _cache[key] = (now(), out)
    return out


# ── Where you're staying: a hotel or a street address ──────────────────────────────────────────
#
# Open-Meteo knows cities and postal codes only (GeoNames), so "Hotel Carlota" or "Calle Río Amazonas 73"
# found nothing and the trip's pin fell back to the city's center: Leave by, distances and the weather were
# read from the wrong place (review 2026-11-13, Fix-first #19). A stay is found by a ladder instead:
#
#   1. Google Places API (New) Text Search, when GOOGLE_MAPS_API_KEY is set. The field mask asks for the
#      name, the address and the pin only (all three are Text Search Pro, the cheapest SKU that has a pin:
#      developers.google.com/maps/documentation/places/web-service/text-search), biased to a 50 km circle
#      around the trip's city (the most `locationBias.circle.radius` takes). Google's terms let a pin be
#      cached for up to 30 days; this keeps it a day. The screen shows "Google Maps" under its results.
#   2. Photon (photon.komoot.io), OpenStreetMap's search, free and without a key: "You can use the API for
#      your project, but please be fair" (its own page). It is built for search as you type, which
#      Nominatim's usage policy forbids, so Nominatim is not a rung. Restricted to a box around the city
#      (`bbox`). Data © OpenStreetMap contributors (ODbL), said under its results.
#
# A failed Google request falls to Photon; a failed Photon is the same Unavailable as the city search.
# Every answer is kept a day (per query, city and rung), so a line typed twice is one request.
#
# Google is capped by the month like the app's other paid calls (transit.py's Routes, flights.py's
# AeroAPI): `places_monthly_calls` in the trip database's settings, 1,000 by default. Each Google request
# counts; at the cap the search goes straight to Photon until the month turns. Searching as you type is
# many requests, and without a cap a busy month would run past the free calls into Google's bill.

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
PLACES_FIELDS = "places.displayName,places.formattedAddress,places.location"
PLACES_RADIUS_M = 50000.0        # Google's maximum for a bias circle
PHOTON_URL = "https://photon.komoot.io/api/"
PHOTON_BOX_DEG = 0.35            # about 40 km each way from the city's center
STAY_RESULTS = 5
# A generic name: never the repository, a person or an address (Photon asks for nothing; this is manners).
USER_AGENT = "SelfHostedTripPlanner/1.0 (personal, non-commercial)"
SOURCE_NAMES = {"google": "Google Maps", "osm": "OpenStreetMap"}
PLACES_CAP_KEY = "places_monthly_calls"
DEFAULT_PLACES_CAP = 1000


def _places_calls_key(at: float) -> str:
    return "places_calls:" + time.strftime("%Y-%m", time.gmtime(at))


def places_usage(at: Optional[float] = None) -> Dict[str, Any]:
    """This month's Google place searches against the cap: {month, calls, cap}."""
    from apps.trip import db

    at = time.time() if at is None else at
    conn = db.connect()
    try:
        rows = dict(conn.execute("SELECT key, value FROM settings WHERE key IN (?, ?)",
                                 (PLACES_CAP_KEY, _places_calls_key(at))).fetchall())
    finally:
        conn.close()
    try:
        cap = max(0, int(rows.get(PLACES_CAP_KEY) or DEFAULT_PLACES_CAP))
    except ValueError:
        cap = DEFAULT_PLACES_CAP
    return {"month": time.strftime("%Y-%m", time.gmtime(at)), "calls": int(rows.get(_places_calls_key(at)) or 0),
            "cap": cap}


def _take_places_call(at: float) -> bool:
    """Count one Google place search this month, if the cap allows it: True to ask Google, False for
    Photon. One statement counts it, so two searches at once cannot both take the last call. A database
    that cannot be read answers False: Photon is free, Google is not."""
    import sqlite3

    from apps.trip import db

    try:
        cap = places_usage(at)["cap"]
        if cap <= 0:
            return False
        conn = db.connect()
        try:
            cur = conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, '1') ON CONFLICT(key) DO UPDATE SET "
                "value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) WHERE CAST(value AS INTEGER) < ?",
                (_places_calls_key(at), cap))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        log.warning("trip: the place search's monthly count could not be read, using OpenStreetMap: %s", exc)
        return False


def _google_key() -> str:
    import os

    return (os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip()


def _near(near: Any) -> Optional[Dict[str, Any]]:
    """The trip's city as the bias: {lat, lon} plus whatever else it carried, or None."""
    if not isinstance(near, dict):
        return None
    try:
        lat, lon = float(near["lat"]), float(near["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    out = {"lat": lat, "lon": lon}
    for key in ("timezone", "country", "country_code", "region"):
        if isinstance(near.get(key), str) and near[key].strip():
            out[key] = near[key].strip()[:80]
    return out


def _stay(name: str, address: str, lat: float, lon: float, near: Optional[Dict[str, Any]], source: str,
          country: Optional[str] = None, country_code: Optional[str] = None, street_only: bool = False) -> Dict[str, Any]:
    """A stay in the same shape as a city (the form reads `name`, `label`, `lat`, `lon`), plus `address`,
    `source` and `street_only` (the pin is a street's middle, not the door). Its zone and currency are the
    trip city's: a hotel is in the city it was searched near."""
    code = (country_code or (near or {}).get("country_code") or "").upper() or None
    label = address if address and address.startswith(name) else ", ".join(x for x in (name, address) if x)
    return {"name": name, "label": label, "address": address or None, "region": None,
            "country": country or (near or {}).get("country"), "country_code": code, "lat": lat, "lon": lon,
            "timezone": (near or {}).get("timezone"), "currency": currency_of(code), "source": source,
            "street_only": street_only}


def _from_google(text: str, near: Optional[Dict[str, Any]], key: str, client: httpx.Client) -> List[Dict[str, Any]]:
    body: Dict[str, Any] = {"textQuery": text, "pageSize": STAY_RESULTS, "languageCode": "en"}
    if near:
        body["locationBias"] = {"circle": {"center": {"latitude": near["lat"], "longitude": near["lon"]},
                                           "radius": PLACES_RADIUS_M}}
    reply = client.post(PLACES_URL, json=body, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": PLACES_FIELDS,
                                                        "User-Agent": USER_AGENT})
    if reply.status_code != 200:
        raise Unavailable("Google's place search answered {}.".format(reply.status_code))
    out = []
    for row in reply.json().get("places") or []:
        if not isinstance(row, dict):
            continue
        try:
            lat, lon = float(row["location"]["latitude"]), float(row["location"]["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        name = ((row.get("displayName") or {}).get("text") or "").strip()
        address = (row.get("formattedAddress") or "").strip()
        if name or address:
            out.append(_stay(name or address, address, lat, lon, near, "google"))
    return out[:STAY_RESULTS]


def _photon_address(p: Dict[str, Any]) -> str:
    street = " ".join(x for x in (p.get("street") or (p.get("name") if p.get("type") == "street" else None),
                                  p.get("housenumber")) if x)
    parts = [street, p.get("locality") or p.get("district"), p.get("city"), p.get("country")]
    seen: List[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ", ".join(seen)


def _from_photon(text: str, near: Optional[Dict[str, Any]], client: httpx.Client) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"q": text, "limit": STAY_RESULTS, "lang": "en"}
    if near:
        d = PHOTON_BOX_DEG
        params["bbox"] = "{:.4f},{:.4f},{:.4f},{:.4f}".format(near["lon"] - d, near["lat"] - d, near["lon"] + d, near["lat"] + d)
        params["lat"], params["lon"] = round(near["lat"], 4), round(near["lon"], 4)
    reply = client.get(PHOTON_URL, params=params, headers={"User-Agent": USER_AGENT})
    if reply.status_code != 200:
        raise Unavailable("The place search answered {}.".format(reply.status_code))
    out = []
    for feature in reply.json().get("features") or []:
        try:
            lon, lat = (float(x) for x in feature["geometry"]["coordinates"][:2])
            props = feature.get("properties") or {}
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        address = _photon_address(props)
        # A hotel has a name; a house number alone has none, and is called by its street and number.
        name = (props.get("name") or "").strip() or address.split(",")[0]
        if not name:
            continue
        out.append(_stay(name, address, lat, lon, near, "osm", country=props.get("country"),
                         country_code=props.get("countrycode"), street_only=props.get("type") == "street"))
    return out[:STAY_RESULTS]


def search_stay(query: Any, near: Any = None, client: Optional[httpx.Client] = None,
                now: Callable[[], float] = time.time, key: Optional[str] = None) -> Dict[str, Any]:
    """Up to five hotels or addresses matching `query`, near the trip's city when `near` ({lat, lon}) is given:
    {"results": [...], "source": "google" | "osm" | None}. Each result is a place as `search` answers one, with
    `address` and `source`; its time zone and currency are the city's."""
    text = _clean(query)
    if len(text) < 2:
        return {"results": [], "source": None}
    bias = _near(near)
    key = _google_key() if key is None else key
    cache_key = "stay|{}|{}|{}".format("g" if key else "o", text.lower(),
                                       "{:.2f},{:.2f}".format(bias["lat"], bias["lon"]) if bias else "-")
    with _lock:
        hit = _cache.get(cache_key)
        if hit and now() - hit[0] < KEEP_SECONDS:
            return hit[1]
    owned = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    answer: Optional[Dict[str, Any]] = None
    try:
        if key and not _take_places_call(now()):
            log.info("trip: this month's Google place searches are at the cap, using OpenStreetMap")
        elif key:
            try:
                answer = {"results": _from_google(text, bias, key, client), "source": "google"}
            except (Unavailable, httpx.HTTPError, ValueError) as exc:
                # The key is never in the message: httpx's error names the URL, which carries no key (a header does).
                log.warning("trip: Google place search failed, using OpenStreetMap: %s", exc)
                answer = None
        if answer is None:
            try:
                answer = {"results": _from_photon(text, bias, client), "source": "osm"}
            except httpx.HTTPError as exc:
                log.warning("trip: OpenStreetMap place search failed: %s", exc)
                raise Unavailable("The place search could not be reached.")
            except ValueError:
                raise Unavailable("The place search answered something unreadable.")
    finally:
        if owned:
            client.close()
    with _lock:
        if len(_cache) > 200:
            _cache.clear()
        _cache[cache_key] = (now(), answer)
    return answer


def reset_for_tests() -> None:
    with _lock:
        _cache.clear()
