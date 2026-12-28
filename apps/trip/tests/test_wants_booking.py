"""Which stops the Book tab lists (plan.wants_booking)."""

from datetime import date

import pytest

from apps.trip import plan

TODAY = date(2026, 10, 13)


def stop(status="unknown", state=None, reservation=None, places=(), on="2026-10-27"):
    return {"date": on, "booking": {"status": status}, "booking_state": state, "reservation": {"status": reservation},
            "places": [{"reserve": False, "how_to_book": "", **p} for p in places]}


@pytest.mark.parametrize("what, s", [
    ("a flight: no Booking, no place", stop()),
    ("a coffee, at a place that takes no bookings", stop(places=[{}])),
    ("a day that has gone, still To book", stop(state="To book", on="2026-10-12")),
    ("booked", stop("booked", "Booked")),
    ("a walk-in", stop("none-needed")),
    ("called off", stop("cancelled", "To book")),
])
def test_nothing_to_book(what, s):
    assert not plan.wants_booking(s, TODAY), what


@pytest.mark.parametrize("what, s", [
    ("marked To book, no window known", stop(state="To book")),
    ("marked To book, no date yet", stop(state="To book", on=None)),
    ("a place that takes reservations", stop(places=[{}, {"reserve": True}])),
    ("a place that says how to book", stop(places=[{"how_to_book": "On their site"}])),
    ("not booked, in Reservation status", stop(reservation="Not booked")),
    ("its window is open", stop("open")),
    ("waiting on a reply", stop("pending")),
    ("today", stop(state="To book", on="2026-10-13")),
])
def test_something_to_book(what, s):
    assert plan.wants_booking(s, TODAY), what
