"""Does the booking link still answer?

`booking_url` is the one field in this app with a hard deadline attached. A
drop opens at 10:00:00 and the link is what you click; discovering at 10:00:01
that it 404s is discovering it at the only moment nothing can be done. Sites
reorganize, restaurants move platform, a slug changes — none of it announces
itself, and nothing here looked.

**Kept separate from `link_verified` on purpose.** That column is a person
saying "this is the real reservation page, not a search page", and it decides
whether the card reads "Reserve on Resy" or "Search Resy". Writing reachability
into it would relabel every button the first time a site had a bad night.

**A 200 is not a live page on Resy.** resy.com is a single-page app: every
address under it, a real venue or a made-up slug, answers 200 with the same
5 KB shell (checked 2026-11-13 and 2026-11-14, byte for byte). So a 200 from
Resy is recorded as "not confirmed", never as ok. What can tell is Resy's
venue data, which Check now and Measure read (`core/availability.py`), and
Check now already writes its verdict here ("(live check)"), which this job
leaves alone. Asking Resy's venue data from this job would be a platform
request on a schedule, which the owner's rule (CLAUDE.md) does not allow.

What counts as alive is deliberately generous. These are booking platforms
behind bot protection, and a 403 to a server in a datacenter says almost
nothing about whether the page works in your browser — so only the codes that
mean *the page is gone* are treated as dead. The alternative is a check that
cries wolf every night, which is a check you turn off.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Restaurant
from app.services.booking_window import now_local

log = logging.getLogger(__name__)

# Only these mean the page is gone. Everything else — 401, 403, 429, 5xx, a
# timeout — is the internet being the internet, and is recorded without being
# called a failure.
DEAD_CODES = (404, 410)

TIMEOUT_SECONDS = 12.0

# A browser-ish header set. Not a disguise: these platforms return 403 to a bare
# client regardless, and the point is to get closer to what the reader will see
# rather than to pretend to be someone else.
HEADERS = {
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


# Hosts that answer 200 for any address under them, so a 200 says nothing
# about whether the page is there.
SHELL_HOSTS = ("resy.com",)

UNCONFIRMED = "not confirmed: {} shows a page at any address; press Check now to ask {}"
NOT_SCHEDULED = "not checked on a schedule: press Check now to ask {}"


def _shell_platform(url: Optional[str]) -> Optional[str]:
    from urllib.parse import urlparse

    host = (urlparse(url or "").hostname or "").lower()
    for shell in SHELL_HOSTS:
        if host == shell or host.endswith("." + shell):
            return "Resy"
    return None


def _classify(status: Optional[int], error: Optional[str], url: Optional[str] = None) -> Tuple[str, bool]:
    """(what to record, is it dead)."""
    if error:
        return ("unreachable: " + error[:80], False)
    if status in DEAD_CODES:
        return ("dead: HTTP {}".format(status), True)
    if status and status >= 500:
        return ("server error: HTTP {}".format(status), False)
    if status and status >= 400:
        # 401/403/429 from a datacenter IP is normal for these platforms.
        return ("blocked: HTTP {}".format(status), False)
    shell = _shell_platform(url)
    if shell:
        return (UNCONFIRMED.format(shell, shell), False)
    return ("ok: HTTP {}".format(status), False)


MAX_REDIRECTS = 5

# The row's link is the restaurant's own site, so it has no Check now (Restaurant.live_check reads the
# booking link): the status says what would work, with the hop's address to paste (second review of
# 2026-11-20, L1).
REDIRECTS_TO_PLATFORM = ("redirects to {name} ({url}): not followed on a schedule. "
                         "Set the booking link to that {name} page to check it.")
HOP_SHOWN = 200          # characters of the hop's address kept in the status


def check_one(url: str) -> Tuple[str, bool]:
    """One page, following its redirects. Returns the status string and
    whether the page is gone.

    Redirects are followed by hand: a restaurant's own reservations page
    that 302s to Resy would otherwise take this nightly request onto the
    platform, which the owner's rule (CLAUDE.md) does not allow. The hop is
    not asked; the row says where it goes, so the booking link can be set
    to that page, which Check now can then ask."""
    import httpx
    from urllib.parse import urljoin

    from app.config import on_a_booking_platform
    from core import availability

    try:
        # GET rather than HEAD: several booking platforms answer HEAD with 405
        # while serving the page perfectly well, which would read as an error
        # every single night.
        with httpx.Client(follow_redirects=False, timeout=TIMEOUT_SECONDS) as client:
            for _ in range(MAX_REDIRECTS + 1):
                response = client.get(url, headers=HEADERS)
                if not response.is_redirect:
                    return _classify(response.status_code, None, url)
                url = urljoin(url, response.headers.get("location", ""))
                if on_a_booking_platform(url):
                    platform = availability.platform_of(url) or "tock"  # tock.com is Tock's short host
                    name = availability.PLATFORM_NAMES.get(platform, platform)
                    return (REDIRECTS_TO_PLATFORM.format(name=name, url=url[:HOP_SHOWN]), False)
        return _classify(None, "too many redirects", url)
    except Exception as exc:
        return _classify(None, "{}: {}".format(type(exc).__name__, exc), url)


def check_links(db: Session, starred_only: bool = True) -> dict:
    """Check every booking link and record what happened. The nightly job's
    pass, so a link on a booking platform (Resy, OpenTable, Tock, SevenRooms)
    is not requested: only restaurants' own sites are.

    By default only the restaurants with drops worth being awake for: the
    starred ones and the restaurant of each planned night not booked yet (the
    same set drop_alarms.plan_alarms arms). It keeps a nightly job to a
    handful of requests rather than one per restaurant in the book.
    """
    stmt = select(Restaurant).where(Restaurant.booking_url.isnot(None), Restaurant.closed.is_(False))
    if starred_only:
        from app.models import PlannedNight
        from app.services.drop_alarms import booked

        chasing = sorted({
            n.restaurant_id
            for n in db.scalars(select(PlannedNight).where(PlannedNight.status != "cancelled")).all()
            if n.restaurant_id is not None and not booked(n) and n.date >= now_local().date()
        })
        stmt = stmt.where(or_(Restaurant.starred.is_(True), Restaurant.id.in_(chasing or [-1])))
    rows = [r for r in db.scalars(stmt).all() if (r.booking_url or "").strip()]

    newly_dead: List[str] = []
    recovered: List[str] = []
    unconfirmed: List[str] = []
    on_a_platform: List[str] = []
    checked = 0

    from core import availability

    for row in rows:
        platform = availability.platform_of(row.booking_url.strip())
        if platform:
            # A booking platform's page is never asked on a schedule (the
            # owner's rule, CLAUDE.md; decided again 2026-11-15): Check now,
            # a press, asks the platform itself and writes its verdict here.
            # What the row already says is left as it is.
            if not row.link_status:
                row.link_status = NOT_SCHEDULED.format(availability.PLATFORM_NAMES.get(platform, platform))
            on_a_platform.append(row.name)
            continue
        was_dead = (row.link_status or "").startswith("dead")
        status, is_dead = check_one(row.booking_url.strip())
        # Check now asked the platform itself; a booking site's page shell
        # answering 200 says less than that did, so it does not overwrite a
        # live verdict. A dead link still does.
        if "(live check)" in (row.link_status or "") and not is_dead:
            row.link_checked_at = now_local()
            checked += 1
            continue
        row.link_status = status
        row.link_checked_at = now_local()
        checked += 1
        if status.startswith("not confirmed"):
            unconfirmed.append(row.name)
        if is_dead and not was_dead:
            newly_dead.append(row.name)
        elif was_dead and not is_dead:
            recovered.append(row.name)
        log.info("link check %s: %s", row.name, status)

    db.commit()
    return {"checked": checked, "newly_dead": newly_dead, "recovered": recovered, "unconfirmed": unconfirmed,
            "on_a_platform": on_a_platform}


def run_link_check(db: Session) -> str:
    """The scheduled job. Returns the line the scheduler records and, on a
    change, the line that reaches your phone."""
    from core import notify

    result = check_links(db)

    if result["newly_dead"]:
        notify.send(
            "Booking link is dead: {}".format(", ".join(result["newly_dead"])),
            "The reservation page returns 404. Fix it before the next drop — "
            "finding this at 10:00:01 on drop morning is finding it too late.",
            priority="high",
            tags="warning",
        )
    if result["recovered"]:
        notify.send(
            "Booking link is back: {}".format(", ".join(result["recovered"])),
            "It answers again.",
            tags="white_check_mark",
        )

    line = "checked {}, {} newly dead, {} recovered".format(
        result["checked"], len(result["newly_dead"]), len(result["recovered"])
    )
    if result["unconfirmed"]:
        line += ", {} not confirmed (Resy answers any address; Check now confirms)".format(
            len(result["unconfirmed"]))
    if result["on_a_platform"]:
        line += ", {} on a booking platform left to Check now".format(len(result["on_a_platform"]))
    return line
