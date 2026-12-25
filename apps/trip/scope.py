"""Which trip a read, a write or a sync is for.

Until 2026-11-11 the trip section held one trip, Mexico City, and every query
read "the snapshot". Notion now holds more trips than that (the Travel Plans
database), so each row the section keeps says which trip it belongs to
(`trip_id`) and each read or delete is scoped to one.

**Mexico City is the default.** Everything that takes a `trip_id` takes `None`
to mean `DEFAULT_TRIP_ID`: the trip the section was built around, whose
databases `.env` names. That keeps every existing caller, and every payload a
phone already holds, exactly as it was. Choosing the *current* trip among
several is later work (the trips list); this is the part that makes a second
trip possible without being able to damage the first.

`DEFAULT_TRIP_ID` is the Notion page id of Mexico City's row in Travel Plans.
It is also in `migrations/009_trips.sql`, and a test holds the two together.
"""

from __future__ import annotations

import contextvars
from typing import Generator, Optional
import contextlib

DEFAULT_TRIP_ID = "86ed4247-bf7f-4050-a691-ba494af2616c"

# The trip a request is for (`?trip=` on any route, routes.py), so the dozens of
# functions that already say "this trip" with `scope.resolve(None)` answer for the
# one on screen without each route threading it by hand. A request has a context
# of its own, so it cannot leak into the next one; a scheduled job has none, and
# is Mexico City's exactly as before. A thread a request starts does not carry it:
# read `resolve()` in the request and hand the id on (research.start does).
_request_trip: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("trip_request_trip", default=None)


def resolve(trip_id: Optional[str] = None) -> str:
    """The trip asked for, else the one this request is for, else Mexico City."""
    return trip_id or _request_trip.get() or DEFAULT_TRIP_ID


@contextlib.contextmanager
def use(trip_id: Optional[str]) -> Generator[None]:
    """Run as a request for `trip_id` (a test, a thread continuing a request)."""
    token = _request_trip.set(trip_id or None)
    try:
        yield
    finally:
        _request_trip.reset(token)


def set_request_trip(trip_id: Optional[str]) -> "contextvars.Token":
    """Called once per request by the route dependency; give the token to `reset_request_trip`."""
    return _request_trip.set(trip_id or None)


def reset_request_trip(token: "contextvars.Token") -> None:
    _request_trip.reset(token)


def setting_key(base: str, trip_id: Optional[str] = None) -> str:
    """A `settings` key for one trip's own value (`guide_sources`, `created_stops`).

    Mexico City keeps the bare names it has always had, so nothing is
    renamed and no value moves; any other trip's is suffixed with its id.
    """
    trip = resolve(trip_id)
    return base if trip == DEFAULT_TRIP_ID else "{}:{}".format(base, trip)
