"""A booking link with the night and the party already filled in.

The spec's Drop mode button is "Open in Resy (deep link with date and party
filled)": at T0 the seconds that matter are the ones spent picking a date. Only
the formats there is evidence for are built; anything else opens the page as
it is, and says so (`filled` is False), rather than guessing a parameter a
platform might ignore or, worse, reject.

  * **Resy**: the venue page (core.availability.resy_page) takes
    `?date=YYYY-MM-DD&seats=N`, the same two the city search takes
    (resy.com/cities/<city>/search?date=…&seats=…). Third-party Resy tools
    document both forms; Check now's own request names them `day` and
    `party_size`, which are the API's, not the page's.
  * **OpenTable**: the restaurant page (core.availability.opentable_page) takes
    `covers=N&dateTime=YYYY-MM-DDTHH:MM`, the format the Date Night research
    rules page in Notion already writes (feature review, 2026-11-13) and
    third-party OpenTable clients send.
  * Neither was opened against the live sites from here (no platform request
    is made to test a link); check one by tapping it on the phone.
  * **Tock, SevenRooms**: no format verified, so the page opens as saved.

Building a link reads nothing from a platform and sends nothing: it is string
work on the saved booking_url.
"""

from datetime import date as date_type
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from core import availability

LABELS = {"resy": "Resy", "opentable": "OpenTable", "tock": "Tock", "sevenrooms": "SevenRooms"}


def _with_query(url: str, params: Dict[str, str], keep: bool) -> str:
    parsed = urlparse(url)
    kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if keep and k not in params]
    query = urlencode(kept + list(params.items()))
    return urlunparse(parsed._replace(query=query, fragment=""))


def filled_link(url: Optional[str], night: date_type, party: int,
                time: Optional[str] = None) -> Tuple[Optional[str], bool]:
    """(the link to open, whether the night and party are in it).

    `time` is "HH:MM", the start of the window: OpenTable's dateTime needs
    one, Resy's page takes none.
    """
    if not url:
        return None, False
    platform = availability.platform_of(url)
    party = max(1, int(party or 2))
    if platform == "resy" and availability.resy_page(url) is not None:
        # The venue page's own query is dropped: an old date saved with the
        # link would otherwise fight the one asked for.
        return _with_query(url, {"date": night.isoformat(), "seats": str(party)}, keep=False), True
    if platform == "opentable" and availability.opentable_page(url) is not None:
        at = "{}T{}".format(night.isoformat(), time or "19:00")
        # rid/restref name the restaurant on an old-style link and stay.
        return _with_query(url, {"covers": str(party), "dateTime": at}, keep=True), True
    return url, False


def open_label(url: Optional[str]) -> str:
    """"Open in Resy", or "Open the booking page" when the platform is unknown."""
    name = LABELS.get(availability.platform_of(url) or "")
    return "Open in {}".format(name) if name else "Open the booking page"


def notify_step(url: Optional[str], night: date_type, party: int, window_label: str,
                time: Optional[str] = None) -> Optional[Dict[str, str]]:
    """The Missed flow's first step: the platform's own cancellation watch, a
    link out. Resy has Notify on the venue page and OpenTable an alert for a
    full night; neither is set from here (nothing signs in), so the step says
    where to tap. None for a platform with no watch the app knows of."""
    platform = availability.platform_of(url)
    link, filled = filled_link(url, night, party, time)
    if platform == "resy" and filled:
        return {"kind": "notify", "platform": "resy", "url": link,
                "label": "Turn on Resy Notify for {}".format(window_label),
                "detail": "On the venue page, tap Notify and choose your window. Then come back and say it's on."}
    if platform == "opentable" and filled:
        return {"kind": "notify", "platform": "opentable", "url": link,
                "label": "Set an OpenTable alert for {}".format(window_label),
                "detail": "On the restaurant page, choose the night and tap Notify me. Then come back and say it's on."}
    return None
