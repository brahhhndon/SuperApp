"""What a booking page really has, asked once, when a person presses Check now.

Until 2026-10-21 the app never asked. Date Night's spec said no code path
may contact Resy, OpenTable or Tock; availability came in only as a scan a
person typed in after looking. The owner changed that rule on that day, and
this module keeps exactly the boundary he set:

  * **Read-only.** It asks what times are open. It never holds, books,
    pays or cancels anything, and it drops the booking tokens a platform
    returns with each slot before anything else sees them.
  * **Anonymous.** No account, no cookies, no sign-in. It sends what the
    platform's own website sends to a visitor who has not logged in, so
    nothing it does can touch the owner's account.
  * **One click, one check.** Nothing here runs on a schedule; the only
    caller is a person pressing a button for one place on one date.

Each platform is a function that takes the booking link, a date and a party
size and returns the open times. What each sends was read from the
platform's own web client and tried by hand first (see CLAUDE.md, "Live
checks"), not guessed.

**Resy** answers a plain request: `3/venue` turns the page's slug into a
venue id, then `4/find` returns that night's slots. It needs the public key
built into resy.com (the same one every visitor's browser sends). It comes
from `RESY_API_KEY`; without it the first check reads it from resy.com's own
script, and so does a check that Resy refuses, once.

**OpenTable** refuses requests from servers outright: Akamai answers 403 to a
plain request and "Access Denied" to the server's own headless browser
(Byparr). So it goes through Apify's OpenTable Availability Checker
(`clearpath/opentable-availability-api`), which reads the same anonymous
availability from real browsers and returns it as data — no OpenTable
account, no booking, about $0.003 a check, billed to `APIFY_TOKEN`. Its
answer was tried by hand first (Contramar, 2026-10-27: `sold_out`). It does
not resolve regional links (`opentable.com.mx` answered "Could not resolve
restaurant URL"), so every OpenTable link is asked as `www.opentable.com`.

**SevenRooms** answers a plain request: its public booking widget returns
each time as `book` (a table) or `request` (a request the venue answers
later). Only `book` is an open table.

**Tock** refuses plain requests (Cloudflare), so it takes two steps
(2026-10-21): the server's own Byparr (`CITY_SOLVER_URL`) opens the
restaurant's page and hands back the anonymous visitor session it was given,
then the calendar the page itself calls (`/api/consumer/calendar/full/v2`) is
asked with that session. The page alone was not enough — it arrives with
its availability uninitialized — but it carries the business id, the
experiences, each experience's open dates and the release schedule.

**An empty answer is three different answers.** A listing that loaded and can
be booked but has no table is *nothing open* (`listed`, no slots). A listing
the platform won't book — "Not available on OpenTable", no online
reservations, a date not released yet — is *not bookable there* (`listed` is
False, `note` says why), and must never be written down as "nothing open":
Pujol's OpenTable page said "Not available on OpenTable" and the first
version reported it as no tables (2026-10-21). Anything else is an error
(`CheckFailed`), never a quiet "nothing".
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from core import clock

log = logging.getLogger("core.availability")

TIMEOUT = 20.0
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Safari/605.1.15")

PLATFORM_NAMES = {"resy": "Resy", "opentable": "OpenTable", "tock": "Tock", "sevenrooms": "SevenRooms"}


class CannotCheck(ValueError):
    """This link cannot be checked from here — a person-sized reason, a 422."""


class LinkUnknown(CannotCheck):
    """The platform says the booking link's restaurant doesn't exist there —
    the link is wrong, which is worth recording on the restaurant."""


class CheckFailed(RuntimeError):
    """The platform did not answer usefully. Worth retrying later; a 502."""


@dataclass
class Slot:
    time: str                  # "19:30", the venue's local time
    kind: str = ""             # "Dining Room", "Bar", "Dinner"…

    def as_dict(self) -> Dict[str, str]:
        return {"time": self.time, "kind": self.kind}


@dataclass
class Result:
    platform: str
    day: date
    party: int
    slots: List[Slot] = field(default_factory=list)
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    venue: str = ""
    venue_id: str = ""
    # False when the platform answered but won't book this listing (or this
    # date) at all; `note` says why, in a sentence. Only a listed result with
    # no slots means "nothing open".
    listed: bool = True
    # True when an unlisted answer is about this date (not released yet, closed
    # that night, by request) and the platform does know the listing: the link
    # is good, so it must not be recorded as one the platform won't book.
    date_only: bool = False
    note: str = ""
    # Tock only: the dates the checked experience(s) are open, from Tock's
    # own calendar — what Date Night's Open dates are for.
    open_dates: List[str] = field(default_factory=list)
    # Tock only: its next scheduled release, "Nov 15, 9:00 AM ET (through Dec
    # 31)" — the drop schedule, from the platform itself.
    next_release: str = ""

    @property
    def state(self) -> str:
        """'open', 'none' (listed, nothing open) or 'unlisted'."""
        if not self.listed:
            return "unlisted"
        return "open" if self.slots else "none"

    def between(self, start: str, end: str) -> List[Slot]:
        """Slots starting inside [start, end], both "HH:MM"."""
        return [s for s in self.slots if start <= s.time <= end]

    def summary(self, limit: int = 12) -> str:
        """'6:00pm, 6:30pm, 9:45pm (+3 more)', 'nothing', or 'not bookable on
        OpenTable' — the last never reads as an empty night."""
        if not self.listed:
            return "not bookable on {}".format(PLATFORM_NAMES.get(self.platform, self.platform))
        if not self.slots:
            return "nothing"
        # A time once, however many experiences or seatings share it: Tock
        # listed Blue Hill's 12:00 twice, once per experience.
        times = list(dict.fromkeys(s.time for s in self.slots))
        head = ", ".join(clock.twelve_hour(t) for t in times[:limit])
        return head + (" (+{} more)".format(len(times) - limit) if len(times) > limit else "")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "platform": self.platform, "platform_name": PLATFORM_NAMES.get(self.platform, self.platform),
            "date": self.day.isoformat(), "party": self.party, "venue": self.venue,
            "slots": [s.as_dict() for s in self.slots], "count": len(self.slots),
            "summary": self.summary(), "checked_at": self.checked_at.isoformat(),
            "venue_id": self.venue_id, "listed": self.listed, "note": self.note, "state": self.state,
        }


# ── Which platform a link is ─────────────────────────────────────────────────

def platform_of(url: Optional[str]) -> Optional[str]:
    host = (urlparse(url or "").hostname or "").lower()
    if host.endswith("resy.com"):
        return "resy"
    if re.search(r"(^|\.)opentable\.[a-z.]+$", host):
        return "opentable"
    if host.endswith("exploretock.com"):
        return "tock"
    if host == "sevenrooms.com" or host.endswith(".sevenrooms.com"):
        return "sevenrooms"
    return None


_RESY_PAGE = re.compile(r"resy\.com/cities/(?P<city>[a-z0-9-]+)/(?:venues/)?(?P<slug>[a-z0-9-]+)/?(?:[?#]|$)", re.I)


def resy_page(url: Optional[str]) -> Optional[Dict[str, str]]:
    """City and slug from a Resy venue page; None for a search or city page."""
    m = _RESY_PAGE.search(url or "")
    if not m or m.group("slug").lower() in ("venues", "search", "list", "lists", "collections"):
        return None
    return {"city": m.group("city").lower(), "slug": m.group("slug").lower()}


_OT_RID = re.compile(r"(?:[?&](?:rid|restref)=|/restaurant/profile/)(\d+)", re.I)
_OT_SLUG = re.compile(r"^/((?:r/)?)([a-z0-9][a-z0-9-]+[a-z0-9])/?$", re.I)


def opentable_page(url: Optional[str]) -> Optional[str]:
    """The link as Apify's checker resolves it: `https://www.opentable.com/r/<slug>`
    or the restaurant's numeric id; None for a search or listing page."""
    if platform_of(url) != "opentable":
        return None
    parsed = urlparse(url or "")
    rid = _OT_RID.search((parsed.path or "") + ("?" + parsed.query if parsed.query else ""))
    if rid:
        return "https://www.opentable.com/restaurant/profile/{}".format(rid.group(1))
    slug = _OT_SLUG.match(parsed.path or "")
    if not slug or slug.group(2).lower() in ("s", "start", "search", "metro", "region", "landmark", "c"):
        return None
    # A restaurant's slug is the same on every regional site; Apify's checker
    # only resolves the .com one. The old-style path without /r/ is kept as is.
    return "https://www.opentable.com/{}{}".format(slug.group(1).lower(), slug.group(2).lower())


def apify_token() -> str:
    return (os.environ.get("APIFY_TOKEN") or "").strip()


# The public booking page: sevenrooms.com/explore/<venue>/reservations/create/search
# or the older sevenrooms.com/reservations/<venue>. fp.sevenrooms.com is a VIP
# access page, not the venue's own booking page.
_SEVENROOMS_PAGE = re.compile(r"^/(?:explore|reservations)/(?P<venue>[a-z0-9][a-z0-9_-]*)(?:/|$)", re.I)


def sevenrooms_page(url: Optional[str]) -> Optional[str]:
    """The venue's SevenRooms id from its booking page, or None."""
    parsed = urlparse(url or "")
    if (parsed.hostname or "").lower() not in ("sevenrooms.com", "www.sevenrooms.com"):
        return None
    m = _SEVENROOMS_PAGE.match(parsed.path or "")
    return m.group("venue").lower() if m else None


def supported(url: Optional[str]) -> bool:
    """Whether Check now can be offered for this link today."""
    platform = platform_of(url)
    if platform == "resy":
        return resy_page(url) is not None
    if platform == "sevenrooms":
        return sevenrooms_page(url) is not None
    if platform == "opentable":
        return bool(apify_token()) and opentable_page(url) is not None
    if platform == "tock":
        return bool(solver_url()) and tock_page(url) is not None
    return False


def why_not(url: Optional[str]) -> str:
    platform = platform_of(url)
    if not url:
        return "There is no booking link to check."
    if platform == "resy":
        return "That Resy link is a search or city page, not the restaurant's own page."
    if platform == "opentable":
        if opentable_page(url) is None:
            return "That OpenTable link is a search or listing page, not the restaurant's own page."
        return "OpenTable checks need APIFY_TOKEN in .env (OpenTable refuses requests from servers)."
    if platform == "tock":
        if tock_page(url) is None:
            return "That Tock link isn't a restaurant's own page."
        return "Tock checks need CITY_SOLVER_URL in .env (the server's Byparr gets past Tock's Cloudflare screen)."
    if platform == "sevenrooms":
        return "That SevenRooms link isn't the venue's own booking page (a VIP access page can't be checked)."
    return "Live checks work for Resy, OpenTable, SevenRooms and Tock pages."


# ── Resy ─────────────────────────────────────────────────────────────────────

# The key resy.com's own script sends for every visitor: public by design,
# set as RESY_API_KEY. Without it, or once Resy refuses it, the key is read
# from resy.com's app bundle (_refresh_resy_key) and kept for the process.
_resy_lock = threading.Lock()
_resy_key_override: Optional[str] = None
_resy_venues: Dict[str, int] = {}


def _resy_key() -> str:
    # A key read again after a refusal wins over the configured one it replaced.
    return _resy_key_override or (os.environ.get("RESY_API_KEY") or "").strip()


def _resy_headers() -> Dict[str, str]:
    # Exactly what the site sends: without Origin and Referer, or without a
    # browser's User-Agent, `4/find` answers 500 with an empty body.
    return {
        "User-Agent": UA,
        "Authorization": 'ResyAPI api_key="{}"'.format(_resy_key()),
        "X-Origin": "https://resy.com",
        "Origin": "https://resy.com",
        "Referer": "https://resy.com/",
        "Cache-Control": "no-cache",
        "Accept": "application/json, text/plain, */*",
    }


def _refresh_resy_key(http: httpx.Client) -> bool:
    """Read the current key from resy.com's own script. True if it changed."""
    global _resy_key_override
    try:
        page = http.get("https://resy.com/", headers={"User-Agent": UA}).text
        script = re.search(r'src="(modules/app\.[0-9a-f]+\.js)"', page)
        if not script:
            return False
        body = http.get("https://resy.com/" + script.group(1), headers={"User-Agent": UA}).text
        found = re.search(r'apiKey:"([A-Za-z0-9]{20,64})"', body)
    except httpx.HTTPError:
        return False
    if not found or found.group(1) == _resy_key():
        return False
    _resy_key_override = found.group(1)
    log.info("availability: Resy's web key changed; using the new one")
    return True


def _resy_get(http: httpx.Client, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
    if not _resy_key():
        _refresh_resy_key(http)
    for attempt in (1, 2):
        try:
            response = http.get("https://api.resy.com/" + path, params=params, headers=_resy_headers())
        except httpx.HTTPError as exc:
            raise CheckFailed("Couldn't reach Resy: {}".format(exc)) from exc
        if response.status_code in (401, 403, 419) and attempt == 1 and _refresh_resy_key(http):
            continue
        if response.status_code == 404:
            raise LinkUnknown("Resy doesn't know that restaurant page — the booking link may be wrong or have moved.")
        if response.status_code >= 400:
            raise CheckFailed("Resy answered {} — try again in a minute.".format(response.status_code))
        try:
            return response.json()
        except ValueError as exc:
            raise CheckFailed("Resy answered with something that isn't data.") from exc
    raise CheckFailed("Resy refused the request.")


def _resy_venue_id(http: httpx.Client, page: Dict[str, str], venue_id: Optional[str] = None) -> int:
    """The venue id for a Resy page: the one already known, the one looked
    up before, or `3/venue` asked once."""
    if venue_id and str(venue_id).isdigit():
        return int(venue_id)
    key = "{city}/{slug}".format(**page)
    with _resy_lock:
        known = _resy_venues.get(key)
    if known is not None:
        return known
    venue = _resy_get(http, "3/venue", {"url_slug": page["slug"], "location": page["city"]})
    found = ((venue.get("id") or {}).get("resy")) if isinstance(venue, dict) else None
    if not found:
        raise CannotCheck("Resy has no venue at that page.")
    with _resy_lock:
        _resy_venues[key] = int(found)
    return int(found)


def check_resy(url: str, day: date, party: int, http: Optional[httpx.Client] = None,
               venue_id: Optional[str] = None) -> Result:
    page = resy_page(url)
    if page is None:
        raise CannotCheck(why_not(url))
    owned = http is None
    http = http or httpx.Client(timeout=TIMEOUT)
    try:
        venue_id = _resy_venue_id(http, page, venue_id)
        found = _resy_get(http, "4/find", {"lat": 0, "long": 0, "day": day.isoformat(),
                                           "party_size": party, "venue_id": venue_id})
    finally:
        if owned:
            http.close()
    venues = ((found.get("results") or {}).get("venues") or []) if isinstance(found, dict) else []
    result = Result(platform="resy", day=day, party=party, venue_id=str(venue_id))
    # A night the restaurant is closed still comes back as the venue with no
    # slots (Le Bernardin, Sun 2026-10-25), so an empty `venues` is Resy not
    # offering this venue at all — not an empty night.
    if not venues:
        result.listed = False
        result.note = "Resy isn't taking bookings for this restaurant."
        return result
    result.venue = ((venues[0].get("venue") or {}).get("name")) or ""
    seen = set()
    for venue in venues:
        for slot in venue.get("slots") or []:
            start = ((slot.get("date") or {}).get("start")) or ""
            # "2026-11-04 22:15:00": the venue's own clock. Only slots on the
            # asked day; Resy's service day can run past midnight.
            if not start.startswith(day.isoformat()):
                continue
            hhmm = start[11:16]
            kind = ((slot.get("config") or {}).get("type")) or ""
            if (hhmm, kind) in seen:
                continue
            seen.add((hhmm, kind))
            # The slot's booking token stays here and goes no further.
            result.slots.append(Slot(time=hhmm, kind=kind))
    result.slots.sort(key=lambda s: s.time)
    return result


# ── How far ahead a page books ───────────────────────────────────────────────

# How many days of Resy's calendar to ask for. Its answer's
# `last_calendar_day` is the venue's own last bookable date whatever range is
# asked (Golden Diner, 2026-11-03: Dec 2 asked to Mar 3), so this only bounds
# the rows that come back.
MEASURE_DAYS = 120


@dataclass
class Window:
    """The last date a booking page is taking reservations for."""
    platform: str
    last_day: date
    venue_id: str = ""


def measure_window(url: Optional[str], today: date, party: int = 2, http: Optional[httpx.Client] = None,
                   venue_id: Optional[str] = None) -> Window:
    """How far ahead a restaurant is booking, from the platform's own
    calendar: Days out measured rather than read in an article. Golden
    Diner's press said 30 days; Resy's calendar ended 29 days out, which is
    what Days out means to the drop alarms (2026-11-03).

    Resy only, in one calendar request (plus the venue lookup the first
    time), so one press is one check like Check now. OpenTable answers one
    night per paid lookup and SevenRooms three days per request, so finding
    their last date would take many requests a press; they say so instead.
    """
    page = resy_page(url)
    if page is None:
        platform = platform_of(url)
        if platform in PLATFORM_NAMES and platform != "resy":
            raise CannotCheck("Measuring reads Resy's calendar. {} answers one night at a time, so its window "
                              "can't be read in one check.".format(PLATFORM_NAMES[platform]))
        raise CannotCheck(why_not(url))
    found_id, calendar = _resy_calendar(page, today, today + timedelta(days=MEASURE_DAYS), party, http, venue_id)
    last = _iso_day(calendar.get("last_calendar_day"))
    if last is None:
        raise CheckFailed("Resy's calendar didn't say how far ahead it books.")
    return Window(platform="resy", last_day=last, venue_id=str(found_id))


def _resy_calendar(page: Dict[str, str], start: date, end: date, party: int, http: Optional[httpx.Client],
                   venue_id: Optional[str]) -> Tuple[int, Dict[str, Any]]:
    """A venue's calendar between two dates, in one request (and the venue lookup, when its id isn't known)."""
    owned = http is None
    http = http or httpx.Client(timeout=TIMEOUT)
    try:
        found_id = _resy_venue_id(http, page, venue_id)
        calendar = _resy_get(http, "4/venue/calendar", {
            "venue_id": found_id, "num_seats": party, "start_date": start.isoformat(), "end_date": end.isoformat()})
    finally:
        if owned:
            http.close()
    return found_id, calendar if isinstance(calendar, dict) else {}


def _iso_day(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


# ── Which days have a table at all ───────────────────────────────────────────

# As far ahead as the one trial request asked (2027-01-01); every day came back in one answer.
CALENDAR_DAYS = 59
# Resy's words for a day, and ours. Any other word, or no word, is a day Resy didn't answer for:
# it must never read as "no table".
_RESY_DAY = {"available": "table", "sold out": "sold_out", "closed": "closed"}


@dataclass
class Days:
    """What a booking page's calendar says of each day it answered for: 'table', 'sold_out' or 'closed'.
    A day that isn't in `days` was not answered. `last_day` is the last one it is booking, when it says."""
    days: Dict[date, str]
    last_day: Optional[date] = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def days_with_tables(url: Optional[str], today: date, party: int = 2, http: Optional[httpx.Client] = None,
                     venue_id: Optional[str] = None) -> Days:
    """Which of the next CALENDAR_DAYS days have a table, from Resy's own calendar.

    Resy only, in one calendar request, plus the venue lookup when `venue_id` isn't given and this process
    hasn't looked it up yet. The calendar says that a day has a table and never at what time, so a 10:30pm
    one counts too.
    """
    page = resy_page(url)
    if page is None:
        platform = platform_of(url)
        if platform in PLATFORM_NAMES and platform != "resy":
            raise CannotCheck("Checking your nights reads Resy's calendar, and this place books on {}.".format(
                PLATFORM_NAMES[platform]))
        raise CannotCheck(why_not(url))
    _, calendar = _resy_calendar(page, today, today + timedelta(days=CALENDAR_DAYS), party, http, venue_id)
    days: Dict[date, str] = {}
    scheduled = calendar.get("scheduled")
    for entry in scheduled if isinstance(scheduled, list) else []:
        inventory = entry.get("inventory") if isinstance(entry, dict) else None
        day = _iso_day(entry.get("date")) if isinstance(inventory, dict) else None
        said = _RESY_DAY.get(re.sub(r"[-_\s]+", " ", str(inventory.get("reservation")).lower())) if day else None
        if day and said:
            days[day] = said
    if not days:
        raise CheckFailed("Resy's calendar didn't say which days have a table. Try again in a minute, or look on Resy.")
    return Days(days=days, last_day=_iso_day(calendar.get("last_calendar_day")))


# ── OpenTable, through Apify ─────────────────────────────────────────────────

APIFY_ACTOR = "clearpath~opentable-availability-api"
# Under Cloudflare's 100 seconds for the request that pressed the button:
# the actor gets 75, the call 85. A check costs about $0.003; the cap stops
# any single press from costing more than two cents whatever goes wrong.
APIFY_RUN_SECONDS = 75
APIFY_MAX_USD = 0.02
# OpenTable saying the listing itself can't be booked, as opposed to a night
# with no tables: "does not take online reservations", "Not available on
# OpenTable", "not accepting (online) reservations".
_OT_NOT_BOOKABLE = re.compile(
    r"online reservations|not available on opentable|not accepting (?:online )?reservations|not bookable", re.I)


def check_opentable(url: str, day: date, party: int, http: Optional[httpx.Client] = None) -> Result:
    page = opentable_page(url)
    if page is None:
        raise CannotCheck(why_not(url))
    token = apify_token()
    if not token:
        raise CannotCheck(why_not(url))
    # No stored venue number is used here: it could be another platform's
    # (Rezdôra kept its Resy number after moving), and the link is enough.
    owned = http is None
    http = http or httpx.Client(timeout=APIFY_RUN_SECONDS + 10)
    try:
        response = http.post(
            "https://api.apify.com/v2/acts/{}/run-sync-get-dataset-items".format(APIFY_ACTOR),
            params={"timeout": APIFY_RUN_SECONDS, "maxTotalChargeUsd": APIFY_MAX_USD},
            headers={"Authorization": "Bearer " + token},
            json={"startUrls": [{"url": page}], "date": day.isoformat(), "partySize": party},
        )
    except httpx.HTTPError as exc:
        raise CheckFailed("Couldn't reach Apify: {}".format(exc)) from exc
    finally:
        if owned:
            http.close()
    if response.status_code == 401:
        raise CheckFailed("Apify refused APIFY_TOKEN — make a new token in the Apify console and put it in .env.")
    if response.status_code in (402, 403):
        raise CheckFailed("Apify won't run the check ({}) — the account may be out of credit.".format(response.status_code))
    if response.status_code == 408:
        raise CheckFailed("OpenTable took too long to answer — try again in a minute.")
    if response.status_code >= 300:
        raise CheckFailed("Apify answered {} — try again in a minute.".format(response.status_code))
    try:
        items = response.json()
    except ValueError as exc:
        raise CheckFailed("Apify answered with something that isn't data.") from exc
    item = items[0] if isinstance(items, list) and items else None
    if not isinstance(item, dict):
        raise CheckFailed("OpenTable gave no answer for that restaurant — try again in a minute.")
    status = item.get("status") or ""
    message = str(item.get("statusMessage") or item.get("error") or "").strip()
    unlisted = Result(platform="opentable", day=day, party=party, listed=False,
                      venue=item.get("name") or "", venue_id=str(item.get("restaurantId") or ""))
    if status == "invalid_request":
        # The actor's own words (apify.com/clearpath/opentable-availability-api):
        # "The restaurant does not take online reservations." is a listing
        # OpenTable won't book; "Could not resolve restaurant URL" and
        # "Restaurant not found" are a wrong link; a party outside the
        # restaurant's limits is the party.
        if _OT_NOT_BOOKABLE.search(message):
            unlisted.note = "Not on OpenTable: {}".format(message or "it doesn't take online reservations there.")
            return unlisted
        if re.search(r"party", message, re.I):
            raise CannotCheck("OpenTable won't book that party size there ({}).".format(message))
        raise LinkUnknown("OpenTable doesn't know that restaurant page ({}) — the booking link may be wrong.".format(
            message or "could not resolve it"))
    if status == "not_yet_bookable":
        unlisted.date_only = True
        unlisted.note = "OpenTable isn't taking bookings for that date yet{}.".format(
            " (it books {} days ahead)".format(item["bookingWindowDays"]) if item.get("bookingWindowDays") else "")
        return unlisted
    if status == "check_failed":
        raise CheckFailed("OpenTable didn't answer ({}) — try again in a minute.".format(message or "check failed"))
    if status not in ("available", "sold_out"):
        raise CheckFailed("OpenTable gave an answer the app doesn't know ({!r}) — nothing was recorded.".format(status))
    if status == "sold_out" and _OT_NOT_BOOKABLE.search(message):
        unlisted.note = "Not on OpenTable: {}".format(message)
        return unlisted
    if status == "sold_out" and not item.get("restaurant") and item.get("bookingWindowDays") is None \
            and item.get("maxPartySize") is None:
        # The actor's sign of a listing OpenTable won't book: it answers, but
        # with no restaurant behind it — no details, party limits or booking
        # window. Pujol's "sold out" carried all three (a full night, not a
        # dead listing; scripts/probe-opentable.py, 2026-10-21).
        unlisted.note = "Not on OpenTable: the page doesn't lead to a restaurant OpenTable books."
        return unlisted
    result = Result(platform="opentable", day=day, party=party,
                    venue=item.get("name") or "", venue_id=str(item.get("restaurantId") or ""))
    if status == "sold_out" and message:
        # Kept as said, so a Last check reads "nothing — <OpenTable's reason>"
        # and a reason that turns out to mean "not bookable" can be seen.
        result.note = message
    seen = set()
    for slot in item.get("slots") or []:
        start = str(slot.get("startTime") or slot.get("time") or "")
        # "2026-10-14T21:15": the restaurant's own clock, no offset.
        if len(start) >= 16 and start[:10] == day.isoformat():
            hhmm = start[11:16]
        elif len(start) == 5 and start[2] == ":":
            hhmm = start
        else:
            continue
        kind = slot.get("seating") or slot.get("type") or ""
        if (hhmm, kind) in seen:
            continue
        seen.add((hhmm, kind))
        # `token` and `hash` book the table; they stay here and go no further.
        result.slots.append(Slot(time=hhmm, kind=str(kind)))
    result.slots.sort(key=lambda s: s.time)
    return result


# ── SevenRooms ──────────────────────────────────────────────────────────────

# The public widget every SevenRooms booking page reads, with no account
# (tried by hand for Rezdôra, 2026-10-21). From 18:00, 48 fifteen-minute steps
# either way cover the whole service day. Each time is `book` (a table you can
# take now) or `request` (a request the venue answers later); only `book` is
# an open table. A night with request-only times is a date not released yet —
# Rezdôra's Dec 15 was all `request` while Nov 4 had `book` times.
SEVENROOMS_WIDGET = "https://www.sevenrooms.com/api-yoa/availability/widget/range"


def check_sevenrooms(url: str, day: date, party: int, http: Optional[httpx.Client] = None) -> Result:
    venue = sevenrooms_page(url)
    if venue is None:
        raise CannotCheck(why_not(url))
    owned = http is None
    http = http or httpx.Client(timeout=TIMEOUT)
    try:
        response = http.get(SEVENROOMS_WIDGET, headers={"User-Agent": UA, "Accept": "application/json"}, params={
            "venue": venue, "time_slot": "18:00", "party_size": party, "halo_size_interval": 48,
            "start_date": day.strftime("%m-%d-%Y"), "num_days": 1, "channel": "SEVENROOMS_WIDGET"})
    except httpx.HTTPError as exc:
        raise CheckFailed("Couldn't reach SevenRooms: {}".format(exc)) from exc
    finally:
        if owned:
            http.close()
    if response.status_code in (400, 404):
        raise LinkUnknown("SevenRooms doesn't know that venue — the booking link may be wrong.")
    if response.status_code >= 300:
        raise CheckFailed("SevenRooms answered {} — try again in a minute.".format(response.status_code))
    try:
        shifts = (((response.json().get("data") or {}).get("availability") or {}).get(day.isoformat())) or []
    except (ValueError, AttributeError) as exc:
        raise CheckFailed("SevenRooms answered with something that isn't data.") from exc
    result = Result(platform="sevenrooms", day=day, party=party, venue_id=venue)
    seen = set()
    requests = 0
    for shift in shifts:
        if shift.get("is_closed"):
            continue
        kind = str(shift.get("name") or shift.get("shift_category") or "").strip()
        for slot in shift.get("times") or []:
            stamp = str(slot.get("time_iso") or "")
            if not stamp.startswith(day.isoformat()):
                continue
            if slot.get("type") == "request":
                requests += 1
                continue
            if slot.get("type") != "book" or (stamp[11:16], kind) in seen:
                continue
            seen.add((stamp[11:16], kind))
            # Each time's access id books it; it stays here.
            result.slots.append(Slot(time=stamp[11:16], kind=kind))
    result.slots.sort(key=lambda s: s.time)
    if not result.slots and requests:
        result.listed, result.date_only = False, True
        result.note = "SevenRooms only takes requests for that night — its tables aren't released yet, or it's request-only."
    return result


# ── Tock, through the server's Byparr ───────────────────────────────────────

TOCK = "https://www.exploretock.com"
# The first path segment is the restaurant; these are Tock's own pages.
_TOCK_RESERVED = {"", "api", "search", "city", "explore", "discover", "giftcards", "gift-cards", "login",
                  "signup", "account", "about", "help", "terms", "privacy", "join", "business", "blog"}
_TOCK_EXPERIENCE = re.compile(r"/experience/(\d+)", re.I)
# Byparr spends ~13 seconds on the page. Its session is kept for this long and
# used for every Tock check in that time (Cloudflare's __cf_bm lasts 30
# minutes); what a restaurant's page says is kept longer.
TOCK_SESSION_SECONDS = 20 * 60
TOCK_PAGE_SECONDS = 6 * 60 * 60
_tock_lock = threading.Lock()
_tock_session: Dict[str, Any] = {}
_tock_pages: Dict[str, Dict[str, Any]] = {}


def solver_url() -> str:
    return (os.environ.get("CITY_SOLVER_URL") or "").strip().rstrip("/")


def tock_page(url: Optional[str]) -> Optional[Dict[str, Any]]:
    """{"slug", "experience"} from a Tock link, or None. A link to one
    experience (…/experience/624918/…) narrows a check to that experience."""
    parsed = urlparse(url or "")
    if not (parsed.hostname or "").lower().endswith("exploretock.com"):
        return None
    parts = [p for p in (parsed.path or "").split("/") if p]
    if not parts or parts[0].lower() in _TOCK_RESERVED:
        return None
    m = _TOCK_EXPERIENCE.search(parsed.path or "")
    return {"slug": parts[0].lower(), "experience": int(m.group(1)) if m else None}


def _page_state(html: str) -> Dict[str, Any]:
    """The page's `window.$REDUX_STATE`: a JavaScript object, so `undefined`
    and inline functions are turned into null before reading it as JSON."""
    import json

    m = re.search(r"window\.\$REDUX_STATE\s*=\s*(\{.*?\});?\s*</script>", html or "", re.S)
    if not m:
        raise CheckFailed("Tock's page didn't carry its data — try again in a minute.")
    raw = re.sub(r"(?<=[:\[,])undefined(?=[,\]}])", "null", m.group(1))
    raw = re.sub(r"function\s*\w*\s*\([^)]*\)\s*\{[^{}]*\}", "null", raw)
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise CheckFailed("Tock's page data changed shape — the Tock check needs updating.") from exc


def _tock_open(http: httpx.Client, slug: str) -> Dict[str, Any]:
    """Open the page through Byparr: the session, and what the page says."""
    try:
        response = http.post(solver_url() + "/v1", timeout=90, json={
            "cmd": "request.get", "url": "{}/{}".format(TOCK, slug), "maxTimeout": 60000})
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise CheckFailed("Couldn't reach the server's Byparr for Tock: {}".format(exc)) from exc
    solution = body.get("solution") or {}
    if body.get("status") != "ok" or int(solution.get("status") or 0) >= 400:
        if int(solution.get("status") or 0) == 404:
            raise LinkUnknown("Tock doesn't know that restaurant page — the booking link may be wrong.")
        raise CheckFailed("Byparr couldn't open Tock ({}) — try again in a minute.".format(
            body.get("message") or solution.get("status")))
    state = _page_state(solution.get("response") or "")
    app = state.get("app") or {}
    business = ((app.get("activeAuth") or {}).get("businessId")
                or ((app.get("config") or {}).get("business") or {}).get("id"))
    if not business:
        raise LinkUnknown("Tock's page has no restaurant on it — the booking link may be wrong.")
    cookies = {c.get("name"): c.get("value") for c in solution.get("cookies") or []
               if "exploretock" in (c.get("domain") or "") and c.get("name")}
    now = datetime.now(timezone.utc).timestamp()
    with _tock_lock:
        _tock_session.update({"cookies": cookies, "ua": solution.get("userAgent") or UA, "at": now})
        _tock_pages[slug] = {"business": int(business), "at": now,
                             "releases": (app.get("config") or {}).get("release") or []}
        return dict(_tock_pages[slug])


def _tock_calendar(http: httpx.Client, slug: str, business: int, day: date, party: int) -> Optional[Dict[str, Any]]:
    """The calendar the page itself asks for, or None when the session is refused."""
    import json

    with _tock_lock:
        session = dict(_tock_session)
    try:
        cookie = "; ".join("{}={}".format(k, v) for k, v in (session.get("cookies") or {}).items())
        response = http.post("{}/api/consumer/calendar/full/v2".format(TOCK),
                             headers={"User-Agent": session.get("ua") or UA, "Accept": "application/json",
                                      "Cookie": cookie,
                                      "Origin": TOCK, "Referer": "{}/{}".format(TOCK, slug),
                                      "x-tock-scope": json.dumps({"site": "EXPLORETOCK", "businessId": business})},
                             json={"request": {"date": day.isoformat(), "partySize": party}})
    except httpx.HTTPError as exc:
        raise CheckFailed("Couldn't reach Tock: {}".format(exc)) from exc
    if response.status_code in (401, 403):
        return None
    if response.status_code >= 300:
        raise CheckFailed("Tock answered {} — try again in a minute.".format(response.status_code))
    try:
        return (response.json() or {}).get("result") or {}
    except ValueError as exc:
        raise CheckFailed("Tock answered with something that isn't data.") from exc


def _next_release(releases: List[Dict[str, Any]], day: Optional[date] = None) -> str:
    """'Nov 15, 9:00 AM ET (through Dec 31)': the first scheduled release still
    to come — the first that covers `day`, when one is given. Tock gives the
    release as a wall-clock time with its zone (EST here)."""
    for r in sorted(releases or [], key=lambda r: r.get("activeOn") or ""):
        try:
            opens = datetime.fromisoformat(str(r.get("activeOn")))
            until = date.fromisoformat(str(r.get("openUntil")))
        except ValueError:
            continue
        if opens <= datetime.now() or (day is not None and until < day):
            continue
        return "{} ET (through {} {})".format(clock.moment(opens), until.strftime("%b"), until.day)
    return ""


def check_tock(url: str, day: date, party: int, http: Optional[httpx.Client] = None) -> Result:
    page = tock_page(url)
    if page is None or not solver_url():
        raise CannotCheck(why_not(url))
    slug = page["slug"]
    owned = http is None
    http = http or httpx.Client(timeout=TIMEOUT)
    try:
        now = datetime.now(timezone.utc).timestamp()
        with _tock_lock:
            known = dict(_tock_pages.get(slug) or {})
            fresh = now - float(_tock_session.get("at") or 0) < TOCK_SESSION_SECONDS
        if not known or not fresh or now - float(known.get("at") or 0) > TOCK_PAGE_SECONDS:
            known = _tock_open(http, slug)
        found = _tock_calendar(http, slug, known["business"], day, party)
        if found is None:
            # The session went stale or was refused: one fresh one, once.
            known = _tock_open(http, slug)
            found = _tock_calendar(http, slug, known["business"], day, party)
            if found is None:
                raise CheckFailed("Tock refused the check even with a fresh session — try again later.")
    finally:
        if owned:
            http.close()

    names = {t.get("id"): str(t.get("name") or "").strip() for t in found.get("ticketType") or []
             if not t.get("unlisted") and t.get("isBookable", True)}
    wanted = {page["experience"]} if page["experience"] else set(names)
    result = Result(platform="tock", day=day, party=party, venue_id=str(known["business"]),
                    next_release=_next_release(known.get("releases") or []))
    # Each experience's own open dates, kept for Date Night's Open dates.
    result.open_dates = sorted({d for c in found.get("ticketTypeCalendarDetails") or []
                                if c.get("ticketTypeId") in wanted for d in c.get("openDate") or []})
    groups = (((found.get("ticketGroupByBusinessDay") or {}).get(day.isoformat()) or {})
              .get("ticketGroupByDate") or {}).get(day.isoformat()) or {}
    offered = False
    seen = set()
    for group in groups.get("ticketGroup") or []:
        kinds = [names[p.get("ticketTypeId")] for p in group.get("ticketTypePrice") or []
                 if p.get("ticketTypeId") in wanted and p.get("ticketTypeId") in names]
        if not kinds:
            continue
        offered = True
        fits = (int(group.get("minPurchaseSize") or 1) <= party <= int(group.get("maxPurchaseSize") or party)
                and int(group.get("availableTickets") or 0) >= party)
        hhmm = str(group.get("time") or "")[:5]
        for kind in kinds:
            if fits and len(hhmm) == 5 and (hhmm, kind) not in seen:
                seen.add((hhmm, kind))
                # Prices and ticket ids stay here; only the time and the experience go on.
                result.slots.append(Slot(time=hhmm, kind=kind))
    result.slots.sort(key=lambda s: (s.time, s.kind))
    if not offered:
        result.listed, result.date_only = False, True
        if result.open_dates and day.isoformat() <= result.open_dates[-1]:
            # Inside the dates Tock has published: a night it isn't open.
            result.note = "Tock lists nothing that night — it's closed then."
        else:
            covering = _next_release(known.get("releases") or [], day)
            result.note = "Tock hasn't released that night yet.{}".format(
                " It releases {}.".format(covering) if covering else "")
    return result


# ── The one entry point ──────────────────────────────────────────────────────

CHECKERS: Dict[str, Callable[..., Result]] = {"resy": check_resy, "opentable": check_opentable,
                                              "sevenrooms": check_sevenrooms, "tock": check_tock}


def check(url: Optional[str], day: date, party: int = 2, http: Optional[httpx.Client] = None,
          venue_id: Optional[str] = None) -> Result:
    """What is open at this booking link on this day for this many people.

    `venue_id` is the platform's id for the restaurant when it is already
    known (kept on the restaurant after the first check); it saves a lookup.
    """
    if not 1 <= int(party) <= 20:
        raise CannotCheck("Party size is 1 to 20.")
    if not supported(url):
        raise CannotCheck(why_not(url))
    platform = platform_of(url)
    if platform == "resy":
        # Only Resy's lookup is saved by a known id; the others go by the link.
        return check_resy(url, day, int(party), http=http, venue_id=venue_id)
    return CHECKERS[platform](url, day, int(party), http=http)
