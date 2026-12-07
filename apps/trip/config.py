"""A trip's own settings: its time zone, home pin, currency, city and meal times.

The section was written for one trip, and read what is particular to a place from constants:
`TRIP_TIMEZONE` and a pin in outside.py, "pesos" and the MXN feed, "Mexico City" and "Ciudad de
México" in the model prompts and searches, and the meal-time windows in hours.py. A second trip
needs its own. They are columns on its `trips` row (migrations 009 and 010), and `get()` hands
the section one trip's values together.

**Mexico City's values are the defaults, and a column left empty is the default.** A row with
nothing set behaves exactly as the section always has: Mexico City's own row is left empty on
purpose, so it is the default by being unset rather than by a copy of the constants that could
drift from them. Three things follow.

  * `TRIP_TIMEZONE` is still where Mexico City's zone comes from, read each time it is asked
    (a test or a restart changes it), and any trip that has no zone of its own gets it.
  * A trip other than Mexico City that has left a *required* value unset (the zone, the stay's
    pin, the currency) cannot be given a better guess, so it gets Mexico City's and says so
    once in the log; `TripConfig.unset` names what fell back, for the screen that sets a trip up.
    What is only wording (the city, its local name, the language) falls back to less: the trip's
    own name, and none, so a prompt never names a city the trip is not in.
  * It never fails and never makes a file: a database that is not there, or older than the
    `trips` table, reads as no row, and the default holds. The clock helpers (when.py) are
    used by code with no trip database at all.

A row is read at most once every `TTL` seconds, since a plan asks for the zone once per stop.
`clear_cache()` forgets it (tests, and anything that has just written a trip's row).
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, Optional, Tuple

from zoneinfo import ZoneInfo

from apps.trip import country as countries, db, scope

log = logging.getLogger("trip.config")

# Mexico City's values: what an empty column means.
DEFAULT_ZONE = "America/Mexico_City"
DEFAULT_HOME = (19.43260, -99.13320)          # a central point (the Zócalo); a trip sets its own stay
DEFAULT_CITY = "Mexico City"
DEFAULT_LOCAL_CITY = "Ciudad de México"
DEFAULT_LANGUAGE = "Spanish"
DEFAULT_CURRENCY = "MXN"
DEFAULT_COUNTRY = "MX"
DEFAULT_FX_QUOTE = "USD"

# The currency codes in use (ISO 4217; XCG, Curaçao's and Sint Maarten's since 2025, and ZWG, Zimbabwe's since 2024, with the old ANG and ZWL). A code outside this is refused when a trip is made and ignored
# when it is read from Notion's Currency column: "ZZZ" would otherwise be a currency with no rate.
ISO_CURRENCIES = frozenset("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF
CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG
HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA
MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD
RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX
USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG ZWL
""".split())


def zone_ok(name: Any) -> bool:
    """Whether `name` is a time zone the app can use: a real `Area/City` name (or UTC or GMT). Python's
    zoneinfo also loads `Factory` and `localtime`, which are not places and read as nothing useful."""
    if not isinstance(name, str) or not name.strip() or name != name.strip():
        return False
    if "/" not in name and name not in ("UTC", "GMT"):
        return False
    try:
        ZoneInfo(name)
    except Exception:                                                  # noqa: BLE001 - any zoneinfo failure is a bad name
        return False
    return True


def currency_ok(code: Any) -> bool:
    return isinstance(code, str) and code.strip().upper() in ISO_CURRENCIES


# What a price is called, and its symbol. A currency not named here is its code, both ways.
CURRENCIES: Dict[str, Tuple[str, str]] = {
    "MXN": ("pesos", "MX$"), "USD": ("dollars", "$"), "EUR": ("euros", "€"), "GBP": ("pounds", "£"),
    "JPY": ("yen", "¥"), "CAD": ("Canadian dollars", "C$"), "AUD": ("Australian dollars", "A$"),
    "CHF": ("francs", "CHF"), "COP": ("pesos", "COL$"), "ARS": ("pesos", "AR$"), "CLP": ("pesos", "CL$"),
    "BRL": ("reais", "R$"), "INR": ("rupees", "₹"), "THB": ("baht", "฿"), "KRW": ("won", "₩"),
}

# The word a local-language search for opening hours uses ("Los Danzantes" Ciudad de México
# horario). A language not named here is searched in English only.
HOURS_WORDS: Dict[str, str] = {
    "Spanish": "horario", "French": "horaires", "Italian": "orari", "Portuguese": "horário",
    "German": "Öffnungszeiten", "Dutch": "openingstijden",
}

# A rate a feed returns that is not credible for the currency is a wrong feed, not a rate. Only
# MXN has a range worth enforcing (a peso is cents); any other must at least be a positive number.
FX_RANGES: Dict[str, Tuple[float, float]] = {"MXN": (0.01, 1.0)}

TTL = 30.0
_CACHE: Dict[Tuple[str, str], Tuple[float, Optional[Dict[str, Any]]]] = {}
_LOCK = threading.Lock()
_WARNED: set = set()


@dataclass(frozen=True)
class TripConfig:
    trip_id: str
    name: str
    is_default: bool                          # Mexico City, the trip the section was built around
    city: str                                 # as a prompt names it
    local_city: Optional[str]                 # its name in the local language, for searches and the calendar
    language: Optional[str]
    country: Optional[str]                    # ISO alpha-2; what the language, units, emergency number and plug default from
    units: str                                # `metric` or `imperial`
    emergency: Optional[str]                  # the number to ring, from the country
    plug: Optional[Dict[str, Any]]            # {types, volts, hertz}, from the country
    timezone: str
    home: Tuple[float, float]
    home_label: Optional[str]
    currency: str
    currency_word: str
    currency_symbol: str
    fx_quote: str
    fx_rate: Optional[float]                  # set by hand; the feed is read when None
    meals: Dict[str, Tuple[int, int]]         # only the meal windows this trip changes
    unset: Tuple[str, ...]                    # what fell back to Mexico City's, by column name

    @property
    def hours_word(self) -> Optional[str]:
        """The local word for opening hours, or None when the language has none here."""
        return HOURS_WORDS.get(self.language or "")

    def speaks(self, name: str) -> bool:
        """Whether this trip's language is `name`: what turns on a menu reader or driver card in that language."""
        return countries.speaks(self.language, name)

    def muertos_season(self, start: Optional[date], end: Optional[date] = None) -> bool:
        """Whether Día de Muertos is part of this trip: a trip in Mexico whose days take in any of Oct 31 to
        Nov 2 (the Places' Holiday hours days, web lib.js isMuertosDay). What shows the Muertos tab and turns event
        research to the Muertos program; any other trip's research looks for the events of its own city and dates.
        Mexico City with no dates yet keeps it, as it was built around it."""
        if not (self.is_default or (self.country or "").upper() == "MX"):
            return False
        if start is None:
            return self.is_default
        end = end or start
        return any(date(year, 10, 31) <= end and start <= date(year, 11, 2)
                   for year in range(start.year, end.year + 1))

    @property
    def calendar_city(self) -> str:
        """The city a calendar location ends with: its local name, else its name."""
        return self.local_city or self.city


def default_zone_name() -> str:
    """Mexico City's zone, or what `TRIP_TIMEZONE` says: read each time."""
    return (os.environ.get("TRIP_TIMEZONE") or DEFAULT_ZONE).strip() or DEFAULT_ZONE


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
        _WARNED.clear()


def _row(trip: str, conn: Optional[sqlite3.Connection]) -> Optional[Dict[str, Any]]:
    """The trip's row as a dict, or None. Never raises, never makes a database."""
    key = (db.path(), trip)
    now = time.monotonic()
    if conn is None:
        with _LOCK:
            hit = _CACHE.get(key)
        if hit is not None and now - hit[0] < TTL:
            return hit[1]
    row: Optional[Dict[str, Any]] = None
    try:
        if conn is not None:
            found = conn.execute("SELECT * FROM trips WHERE id = ?", (trip,)).fetchone()
            row = dict(found) if found is not None else None
        elif os.path.exists(key[0]):
            own = db.connect()
            try:
                found = own.execute("SELECT * FROM trips WHERE id = ?", (trip,)).fetchone()
                row = dict(found) if found is not None else None
            finally:
                own.close()
    except Exception:                                  # noqa: BLE001 — no table yet, a locked file: the default holds
        log.debug("trip config: no row read for %s", trip, exc_info=True)
        row = None
    with _LOCK:
        _CACHE[key] = (now, row)
    return row


def _text(value: Any) -> Optional[str]:
    return value.strip() or None if isinstance(value, str) else None


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _meals(value: Any, trip: str) -> Dict[str, Tuple[int, int]]:
    """`{"dinner": [1170, 1320]}` as windows; an entry that is not one is left out, and said."""
    if not value:
        return {}
    try:
        raw = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        log.warning("trip config: %s's meal times are not JSON; using the defaults", trip)
        return {}
    out: Dict[str, Tuple[int, int]] = {}
    for name, span in (raw.items() if isinstance(raw, dict) else []):
        ok = (isinstance(name, str) and name.strip() and isinstance(span, (list, tuple)) and len(span) == 2
              and all(isinstance(x, int) and not isinstance(x, bool) for x in span) and 0 <= span[0] < span[1] <= 2880)
        if ok:
            out[name.strip().lower()] = (span[0], span[1])
        else:
            log.warning("trip config: %s's meal time %r is not [start, end] in minutes; left out", trip, name)
    return out


def _build(trip: str, row: Optional[Dict[str, Any]]) -> TripConfig:
    row = row or {}
    default = trip == scope.DEFAULT_TRIP_ID
    unset = []

    timezone = _text(row.get("timezone"))
    if timezone is None:
        unset.append("timezone")
        timezone = default_zone_name()
    lat, lon = _number(row.get("home_lat")), _number(row.get("home_lon"))
    if lat is None or lon is None:
        unset.append("home")
        home = DEFAULT_HOME
    else:
        home = (lat, lon)
    currency = (_text(row.get("currency")) or "").upper()
    if not currency:
        unset.append("currency")
        currency = DEFAULT_CURRENCY
    quote = (_text(row.get("fx_quote")) or "").upper() or DEFAULT_FX_QUOTE
    rate = _number(row.get("fx_rate"))
    word, symbol = CURRENCIES.get(currency, (currency, currency))

    name = _text(row.get("name")) or DEFAULT_CITY
    city = _text(row.get("city")) or (DEFAULT_CITY if default else name)
    local = _text(row.get("local_city")) or (DEFAULT_LOCAL_CITY if default else None)
    country = (_text(row.get("country")) or "").upper()[:2] or (DEFAULT_COUNTRY if default else None)
    # The language a trip names, else (Mexico City) Spanish, else what its country speaks: so a trip made from the
    # geocode needs no table of its own, and one in a country not in countries.py has none and is read in English.
    language = _text(row.get("language")) or (DEFAULT_LANGUAGE if default else countries.language_of(country))
    units = (_text(row.get("units")) or "").lower()
    # Mexico City with none set reads °F, as its owner does (2026-10-22) and its Notion Trip days are written.
    units = units if units in ("metric", "imperial") else ("imperial" if default else countries.units_of(country))

    # Another trip left on Mexico City's zone, pin or currency is a guess nobody made: say so once.
    if not default and unset:
        said = (trip, tuple(unset))
        with _LOCK:
            fresh = said not in _WARNED
            _WARNED.add(said)
        if fresh:
            log.warning("trip config: %s (%s) has no %s set; using Mexico City's", name, trip, ", ".join(unset))

    return TripConfig(
        trip_id=trip, name=name, is_default=default, city=city, local_city=local, language=language,
        country=country, units=units, emergency=countries.emergency_of(country), plug=countries.plug_of(country),
        timezone=timezone, home=home, home_label=_text(row.get("home_label")),
        currency=currency, currency_word=word, currency_symbol=symbol, fx_quote=quote,
        fx_rate=rate if rate and rate > 0 else None, meals=_meals(row.get("meals"), trip), unset=tuple(unset))


def get(trip_id: Optional[str] = None, conn: Optional[sqlite3.Connection] = None) -> TripConfig:
    """One trip's settings (Mexico City's when none is named). With `conn`, the row is read
    through it fresh (a plan being built has one open); without, from the kept copy."""
    trip = scope.resolve(trip_id)
    return _build(trip, _row(trip, conn))


def zone_name(trip_id: Optional[str] = None) -> str:
    return get(trip_id).timezone
