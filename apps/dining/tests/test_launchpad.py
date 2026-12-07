"""The launchpad: server-authoritative timing for a client that wants to act
at the exact moment a drop opens, not sometime after a calendar reminder.

Nothing here logs in, fills a form, or submits a reservation — these endpoints
only ever hand back a URL and a timestamp. See app/routers/alarms.py's
launchpad section for why that line is where it is.
"""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import Restaurant
from app.services.booking_window import today_local


@pytest.fixture()
def clean_stars(db):
    yield
    for row in db.scalars(select(Restaurant).where(Restaurant.starred.is_(True))).all():
        row.starred = False
    db.commit()


def star(db, name):
    restaurant = db.scalar(select(Restaurant).where(Restaurant.name == name))
    restaurant.starred = True
    db.commit()
    return restaurant


def test_nothing_upcoming_without_stars(client, clean_stars):
    body = client.get("/api/launchpad/next").json()
    assert body["entry"] is None
    assert "Nothing starred" in body["message"]

    upcoming = client.get("/api/launchpad/upcoming").json()
    assert upcoming["entries"] == []


def test_next_returns_the_soonest_drop_with_timing_a_client_can_sleep_to(client, db, clean_stars):
    star(db, "Fausto")  # rolling, 9:00 AM — has a booking_url in the seed data

    body = client.get("/api/launchpad/next").json()
    entry = body["entry"]

    assert entry is not None
    assert entry["restaurant_name"] == "Fausto"
    assert entry["booking_url"].startswith("http")
    assert entry["drop_label"]
    # seconds_until has to be positive and roughly consistent with drop_at vs
    # server_time — a client sleeping for a negative number never wakes.
    assert entry["seconds_until"] > 0
    # Bounded rather than tight: Fausto drops daily at 9am for a rolling
    # window, but the *next* one worth alarming on depends on which nights
    # ahead are free, so the real gap swings by several days depending on
    # the weekday the suite happens to run. The point of the assertion is
    # that it's a sane finite wait, not a specific one.
    assert entry["seconds_until"] < 60 * 60 * 24 * 10


def test_restaurants_without_a_booking_url_never_appear(client, db, clean_stars):
    """There's nothing for a client to navigate to, so it isn't offered —
    showing it would mean a countdown that fires and goes nowhere."""
    borgo = star(db, "Borgo")
    borgo.booking_url = None
    db.commit()

    assert client.get("/api/launchpad/next").json()["entry"] is None
    assert client.get("/api/launchpad/upcoming").json()["entries"] == []


def test_busy_nights_are_excluded_same_as_the_calendar_alarms(client, db, clean_stars):
    """Launchpad reuses plan_alarms() rather than reimplementing the
    free-night filter — this pins that it actually does."""
    star(db, "Fausto")
    entries = client.get("/api/launchpad/upcoming", params={"limit": 40}).json()["entries"]
    target_dates = {d for e in entries for d in e["target_dates"]}

    blocked = {
        b["date"]
        for b in client.get("/api/calendar/blocks").json()
        if b["block_type"] in ("busy", "booked")
    }
    assert target_dates & blocked == set()


def test_upcoming_is_sorted_and_respects_limit(client, db, clean_stars):
    star(db, "Fausto")
    star(db, "Carbone")

    body = client.get("/api/launchpad/upcoming", params={"limit": 3}).json()
    entries = body["entries"]

    assert len(entries) <= 3
    assert [e["drop_at"] for e in entries] == sorted(e["drop_at"] for e in entries)
    assert body["message"].endswith("drops.") or body["message"].endswith("drop.")


def test_server_time_travels_with_every_response(client, db, clean_stars):
    """A client computing its own countdown needs the server's clock to
    correct for its own drift — this is why server_time is on every response,
    not just implied by the HTTP Date header."""
    star(db, "Fausto")
    for path in ("/api/launchpad/next", "/api/launchpad/upcoming"):
        body = client.get(path).json()
        assert body["server_time"]


def test_a_browser_gets_the_moments_as_utc_instants(client, db, clean_stars):
    """2026-11-15: the Launch pad screen learned the app's clock offset from
    `server_time`, a New York time with no zone, which a phone in Mexico City
    reads as its own: the board's countdown and Drop mode then ran an hour off.
    `server_now` and each `drop_at_utc` are the same moments as UTC instants."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    star(db, "Fausto")
    ny = ZoneInfo("America/New_York")
    for path in ("/api/launchpad/next", "/api/launchpad/upcoming"):
        body = client.get(path).json()
        assert body["server_now"].endswith("Z")
        local = datetime.fromisoformat(body["server_time"]).replace(tzinfo=ny)
        utc = datetime.fromisoformat(body["server_now"].replace("Z", "+00:00"))
        assert abs((local - utc).total_seconds()) < 1
        entries = body.get("entries") or [body["entry"]]
        for e in entries:
            at = datetime.fromisoformat(e["drop_at"]).replace(tzinfo=ny).astimezone(timezone.utc)
            assert e["drop_at_utc"] == at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_unstarring_removes_it_from_the_launchpad(client, db, clean_stars):
    restaurant = star(db, "Fausto")
    assert client.get("/api/launchpad/next").json()["entry"] is not None

    restaurant.starred = False
    db.commit()

    assert client.get("/api/launchpad/next").json()["entry"] is None
