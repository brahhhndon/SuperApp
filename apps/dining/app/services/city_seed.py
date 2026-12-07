"""Turn NYC Today's event listings into Date Night discovery candidates.

The cheapest signal in the estate, and it only became reachable in Phase 4.

city fetches roughly twenty pages per search across twelve sources and parses out
hundreds of events, each carrying a venue, an address and a resolved
neighborhood. It spends **no LLM tokens at all** doing this — it is parsing,
not extraction. dining meanwhile pays a model to read news articles looking for
restaurant names.

So the venues are already sitting in memory, already geocoded, already free.
This walks them and creates discovery candidates for the food places dining has
never heard of, with no model call anywhere in the path.

## Why this is deliberately conservative

A `Discovery` means "a candidate restaurant opening", and a human reviews every
one. A false positive is not free — it costs the attention of the person doing
that review, and enough of them make the screen worth ignoring. Event listings
are a *weaker* signal than a news article: a Music event at a bar says the bar
exists, not that it opened.

Three filters, all of which must pass:

  * the venue is a food place — city's own categorizer said Food or Market, or
    the event text carries an opening signal ("now open", "debut", "pop-up");
  * dining has never heard of it, by the same `normalize_name` key the news
    pipeline dedupes on, so a place already in `restaurants` or `discoveries`
    is skipped rather than duplicated;
  * it resolves to a real neighborhood through `core/geo_nyc`, so the
    `priority_tier` that decides where it appears on the screen is a fact rather
    than a guess.

And a per-run cap, because one busy Saturday in Williamsburg should not put two
hundred rows in front of anybody.

Rows are marked plainly — `source_name` says NYC Today and names the underlying
source — because the provenance is weaker than a news article's and the reviewer
should be able to see that at a glance.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Discovery, Restaurant, normalize_name
from core import geo_nyc

log = logging.getLogger(__name__)

# city's own category vocabulary — see its `_guess_category`. These are the two
# that mean "somewhere you eat" rather than "somewhere with a stage".
FOOD_CATEGORIES = {"Food", "Market"}

# An opening signal in the event's own words. Deliberately narrow: "new" alone
# matches "new album" and "New York", so it is not in here.
OPENING_SIGNAL = re.compile(
    r"\b(now open|newly opened|grand opening|soft opening|just opened|"
    r"opening (?:party|night|week|celebration)|debut(?:s|ing)?|"
    r"pop[- ]?up|first location|new location)\b",
    re.IGNORECASE,
)

# Venue strings that are not restaurants however they are categorized. city
# lists park programming and street fairs under Food often enough to matter.
NOT_A_VENUE = re.compile(
    r"^\s*(tba|tbd|various|multiple|online|virtual|see (?:website|description)|"
    r"[a-z ]*park|[a-z ]*plaza|[a-z ]*square)\s*$",
    re.IGNORECASE,
)

MAX_PER_RUN = 12
MIN_VENUE_LENGTH = 3


@dataclass
class SeedResult:
    """What one pass did, for the log and for tests."""

    considered: int = 0
    food_venues: int = 0
    created: int = 0
    skipped_known: int = 0
    skipped_unplaceable: int = 0
    skipped_not_food: int = 0
    capped: int = 0
    names: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "considered": self.considered,
            "food_venues": self.food_venues,
            "created": self.created,
            "skipped_known": self.skipped_known,
            "skipped_unplaceable": self.skipped_unplaceable,
            "skipped_not_food": self.skipped_not_food,
            "capped": self.capped,
            "names": list(self.names),
        }


def _looks_like_food(event: Dict[str, Any]) -> bool:
    if (event.get("category") or "") in FOOD_CATEGORIES:
        return True
    text = " ".join(
        str(event.get(k) or "") for k in ("title", "description")
    )
    return bool(OPENING_SIGNAL.search(text))


def _venue_of(event: Dict[str, Any]) -> Optional[str]:
    venue = (event.get("venue") or "").strip()
    if len(venue) < MIN_VENUE_LENGTH or NOT_A_VENUE.match(venue):
        return None
    return venue


def _tier_for(neighborhood_key: str, borough: Optional[str]) -> Optional[str]:
    """Which section of the Discoveries screen this belongs under.

    The news pipeline's tiers are greenpoint | brooklyn | manhattan, and this
    has to speak the same vocabulary or the row lands nowhere the UI renders.
    """
    if neighborhood_key == "greenpoint":
        return "greenpoint"
    if borough == "brooklyn":
        return "brooklyn"
    if borough == "manhattan":
        return "manhattan"
    return None


def _known_names(db: Session) -> set:
    """Everything dining already has, by the news pipeline's own dedup key."""
    names = {normalize_name(r.name) for r in db.scalars(select(Restaurant)).all()}
    names |= {d.normalized_name for d in db.scalars(select(Discovery)).all()}
    return names


def seed_from_events(
    db: Session,
    events: Iterable[Dict[str, Any]],
    max_per_run: int = MAX_PER_RUN,
) -> SeedResult:
    """Create discovery rows for food venues dining has never heard of.

    Commits once at the end, and only if something was created. Never updates
    an existing row: a listing knows less than the article that made the row,
    and overwriting a real opening date with "we saw a gig here" would be a
    downgrade.
    """
    result = SeedResult()
    known = _known_names(db)
    seen_this_run = set()
    now = datetime.now(timezone.utc)

    for event in events:
        result.considered += 1

        venue = _venue_of(event)
        if not venue:
            continue

        if not _looks_like_food(event):
            result.skipped_not_food += 1
            continue
        result.food_venues += 1

        norm = normalize_name(venue)
        if not norm or norm in known or norm in seen_this_run:
            result.skipped_known += 1
            continue

        keys = geo_nyc.neighborhoods_of(
            address=event.get("address") or "",
            zip_code=str(event.get("zip_code") or ""),
            venue=venue,
        ) or list(event.get("neighborhood_keys") or [])
        if not keys:
            result.skipped_unplaceable += 1
            continue

        borough = geo_nyc.borough_of(
            address=event.get("address") or "",
            zip_code=str(event.get("zip_code") or ""),
        )
        tier = _tier_for(keys[0], borough)
        if not tier:
            result.skipped_unplaceable += 1
            continue

        if result.created >= max_per_run:
            result.capped += 1
            continue

        source = (event.get("source") or "an event listing").strip()
        db.add(
            Discovery(
                name=venue,
                normalized_name=norm,
                neighborhood=geo_nyc.neighborhood_label(keys[0]) or keys[0],
                borough=borough,
                summary="Seen hosting “{}” on {}.".format(
                    (event.get("title") or "an event").strip()[:120],
                    event.get("_event_date") or "an unlisted date",
                ),
                source_url=event.get("url") or None,
                # Named so a reviewer can see at a glance that this came from a
                # listing rather than from press, and weigh it accordingly.
                source_name="NYC Today · {}".format(source),
                # No opening date and no status: a listing does not know when
                # the place opened, and a fabricated date would outrank a real
                # one found later. See PRECISION_RANK in discoveries.py.
                opening_date=None,
                opening_status=None,
                opening_date_precision=None,
                priority_tier=tier,
                status="new",
                first_seen_at=now,
                research_attempts=0,
                research_next_at=None,
            )
        )
        seen_this_run.add(norm)
        result.created += 1
        result.names.append(venue)

    if result.created:
        db.commit()
        log.info("city seeding created %s discovery candidate(s): %s",
                 result.created, ", ".join(result.names))
    return result
