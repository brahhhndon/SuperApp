"""The Google Calendar layer: reading events, and reconciling what they mean.

This is the code that decides an evening is gone. Getting it wrong in one
direction hides free nights; in the other it sends you chasing a table on a
night you're in Springfield. None of it needs network — classify_event is pure,
and sync_calendar's only outside call is stubbed here.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import CalendarBlock
from app.services import google_calendar
from app.services.booking_window import today_local
from app.services.google_calendar import ALARM_TAG_VALUE, APP_TAG_KEY, APP_TAG_VALUE


def timed(summary, start_hour, end_hour, day="2026-09-10", **extra):
    event = {
        "summary": summary,
        "start": {"dateTime": "{}T{:02d}:00:00-04:00".format(day, start_hour)},
        "end": {"dateTime": "{}T{:02d}:00:00-04:00".format(day, end_hour)},
    }
    event.update(extra)
    return event


def all_day(summary, start, end, **extra):
    """`end` is exclusive, the way Google sends it."""
    event = {"summary": summary, "start": {"date": start}, "end": {"date": end}}
    event.update(extra)
    return event


# ── classify_event ───────────────────────────────────────────────────────────


def test_lunch_does_not_block_dinner():
    assert google_calendar.classify_event(timed("Standup", 11, 12)) is None


def test_an_evening_event_is_busy():
    days, block_type, label = google_calendar.classify_event(timed("Drinks with Sam", 19, 21))
    assert days == [date(2026, 9, 10)]
    assert block_type == "busy"
    assert label == "Drinks with Sam"


def test_an_event_ending_right_at_the_evening_boundary_is_ignored():
    # Ends at 17:00, which is when the evening starts — no overlap.
    assert google_calendar.classify_event(timed("Afternoon thing", 15, 17)) is None
    # Starts at 22:00: late, but it does overlap.
    assert google_calendar.classify_event(timed("Late thing", 22, 23))[1] == "busy"


@pytest.mark.parametrize(
    "summary",
    ["Springfield trip", "Sam & Alex visiting", "Boat day on the lake", "Family staying"],
)
def test_travel_and_houseguests_read_as_busy(summary):
    days, block_type, _ = google_calendar.classify_event(
        all_day(summary, "2026-08-17", "2026-08-18")
    )
    assert block_type == "busy"
    assert days == [date(2026, 8, 17)]


@pytest.mark.parametrize("summary", ["Fly home", "Arrive JFK", "Depart for Riverton", "Tentative"])
def test_arrival_and_departure_days_read_as_maybe(summary):
    """Half the evening usually survives a travel day, so it stays selectable."""
    _, block_type, _ = google_calendar.classify_event(
        all_day(summary, "2026-08-20", "2026-08-21")
    )
    assert block_type == "maybe"


def test_an_unrecognized_all_day_event_is_maybe_not_busy():
    """It might be a birthday reminder. Flag the night as uncertain rather
    than deleting it from consideration."""
    _, block_type, _ = google_calendar.classify_event(
        all_day("Something ambiguous", "2026-08-25", "2026-08-26")
    )
    assert block_type == "maybe"


def test_multi_day_all_day_event_expands_and_respects_the_exclusive_end():
    days, block_type, _ = google_calendar.classify_event(
        all_day("Springfield trip", "2026-08-17", "2026-08-20")
    )
    # Google's end date is exclusive: the 20th is a travel-free day.
    assert days == [date(2026, 8, 17), date(2026, 8, 18), date(2026, 8, 19)]
    assert block_type == "busy"


def test_a_timed_event_spanning_days_blocks_every_evening_it_covers():
    """A work trip entered with times takes every evening it covers, not
    only its first: otherwise drop alarms fire for nights he is on
    the West Coast (review of 2026-11-20, M3). The end is in Pacific time, which
    is 9pm in New York, so the 10th's evening is taken too."""
    trip = {
        "summary": "Work trip Springfield",
        "start": {"dateTime": "2026-12-07T08:00:00-05:00"},
        "end": {"dateTime": "2026-12-10T18:00:00-08:00"},
    }
    days, block_type, label = google_calendar.classify_event(trip)
    assert days == [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)]
    assert (block_type, label) == ("busy", "Work trip Springfield")


def test_a_timed_event_starting_after_the_evening_blocks_the_nights_it_covers():
    """Starting at 11:30pm leaves its own evening alone, but the next day's
    evening is inside it; it ends at noon, before the 13th's evening."""
    late = {
        "summary": "Flight + hotel",
        "start": {"dateTime": "2026-12-11T23:30:00-05:00"},
        "end": {"dateTime": "2026-12-13T12:00:00-05:00"},
    }
    days, block_type, _ = google_calendar.classify_event(late)
    assert days == [date(2026, 12, 12)]
    assert block_type == "busy"


def test_an_overnight_event_ending_before_the_evening_blocks_only_its_own():
    days, _, _ = google_calendar.classify_event({
        "summary": "Party",
        "start": {"dateTime": "2026-12-11T21:00:00-05:00"},
        "end": {"dateTime": "2026-12-12T02:00:00-05:00"},
    })
    assert days == [date(2026, 12, 11)]


def test_declined_events_are_ignored():
    event = timed("Party I'm skipping", 19, 22)
    event["attendees"] = [{"self": True, "responseStatus": "declined"}]
    assert google_calendar.classify_event(event) is None


def test_events_marked_free_are_ignored():
    assert google_calendar.classify_event(timed("FYI", 19, 21, transparency="transparent")) is None


def test_canceled_events_are_ignored():
    assert google_calendar.classify_event(timed("Off", 19, 21, status="cancelled")) is None


def test_our_own_hold_reads_as_booked():
    event = timed(
        "Date night — Fausto",
        19,
        21,
        extendedProperties={"private": {APP_TAG_KEY: APP_TAG_VALUE}},
    )
    _, block_type, label = google_calendar.classify_event(event)
    assert block_type == "booked"
    assert label == "Date night — Fausto"


def test_a_dinner_reservation_by_name_reads_as_booked():
    _, block_type, _ = google_calendar.classify_event(timed("Dinner at Borgo", 19, 21))
    assert block_type == "booked"


def test_our_own_drop_alarm_is_ignored_entirely():
    """The trap this guards: an alarm written at 9 AM for a free night gets
    read back by the next sync, marks the day busy, and cancels the very night
    it was advertising."""
    event = timed(
        "Books open: Torrisi — for Sat Sep 12",
        9,
        9,
        extendedProperties={"private": {APP_TAG_KEY: ALARM_TAG_VALUE}},
    )
    assert google_calendar.classify_event(event) is None

    # Even a midnight drop, which is nowhere near the evening window anyway.
    midnight = {
        "summary": "Books open: I Sodi",
        "start": {"dateTime": "2026-09-10T00:00:00-04:00"},
        "end": {"dateTime": "2026-09-10T00:15:00-04:00"},
        "extendedProperties": {"private": {APP_TAG_KEY: ALARM_TAG_VALUE}},
    }
    assert google_calendar.classify_event(midnight) is None


def test_an_event_with_no_usable_start_is_ignored():
    assert google_calendar.classify_event({"summary": "Broken", "start": {}}) is None


# ── sync_calendar reconciliation ─────────────────────────────────────────────


@pytest.fixture()
def stub_fetch(monkeypatch):
    """Replace the one call that touches the network."""

    def install(events):
        monkeypatch.setattr(
            google_calendar,
            "fetch_events",
            lambda start, end, db=None, calendar=None: list(events),
        )

    return install


@pytest.fixture()
def stub_calendars(monkeypatch):
    """Pretend the account has several calendars, each with its own events."""

    def install(by_calendar):
        calendars = [{"id": key, "label": key.title()} for key in by_calendar]
        monkeypatch.setattr(google_calendar, "read_calendars", lambda db=None: calendars)
        monkeypatch.setattr(
            google_calendar,
            "fetch_events",
            lambda start, end, db=None, calendar=None: list(by_calendar.get(calendar, [])),
        )
        return calendars

    return install


def _cleanup(db, *dates):
    for value in dates:
        row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == value))
        if row is not None:
            db.delete(row)
    db.commit()


def test_sync_creates_updates_and_removes_its_own_rows(db, stub_fetch):
    day = today_local() + timedelta(days=65)
    iso = day.isoformat()

    stub_fetch([timed("Concert", 19, 22, day=iso)])
    result = google_calendar.sync_calendar(db)
    assert result.ok
    assert result.created == 1

    row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == day))
    assert (row.block_type, row.label, row.source) == ("busy", "Concert", "google_sync")

    # Same day, renamed event → an update, not a duplicate.
    stub_fetch([timed("Concert (moved)", 19, 22, day=iso)])
    result = google_calendar.sync_calendar(db)
    assert (result.created, result.updated) == (0, 1)
    db.expire_all()
    assert db.scalar(select(CalendarBlock).where(CalendarBlock.date == day)).label == "Concert (moved)"

    # Event deleted upstream → the row goes with it.
    stub_fetch([])
    result = google_calendar.sync_calendar(db)
    assert result.removed == 1
    assert db.scalar(select(CalendarBlock).where(CalendarBlock.date == day)) is None


def test_sync_never_touches_manual_rows(db, stub_fetch):
    """The seeded August calendar is manual. A sync that returns nothing must
    leave every one of those days exactly where it found them."""
    before = {
        row.date: (row.block_type, row.label)
        for row in db.scalars(select(CalendarBlock).where(CalendarBlock.source == "manual")).all()
    }
    assert before  # the seed is there

    stub_fetch([])
    result = google_calendar.sync_calendar(db)
    assert result.ok
    assert result.removed == 0

    db.expire_all()
    after = {
        row.date: (row.block_type, row.label)
        for row in db.scalars(select(CalendarBlock).where(CalendarBlock.source == "manual")).all()
    }
    assert after == before


def test_a_manual_row_wins_over_a_google_event_on_the_same_day(db, stub_fetch):
    """You marked the night busy by hand. Google says you have a 7 PM call.
    Your label survives."""
    day = today_local() + timedelta(days=66)
    db.add(CalendarBlock(date=day, block_type="busy", label="Anniversary", source="manual"))
    db.commit()

    stub_fetch([timed("Some call", 19, 20, day=day.isoformat())])
    google_calendar.sync_calendar(db)

    db.expire_all()
    row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == day))
    assert (row.label, row.source) == ("Anniversary", "manual")
    _cleanup(db, day)


def test_booked_beats_busy_beats_maybe_on_a_crowded_day(db, stub_fetch):
    day = today_local() + timedelta(days=67)
    iso = day.isoformat()
    stub_fetch(
        [
            all_day("Parents visiting", iso, (day + timedelta(days=1)).isoformat()),
            timed("Something", 19, 20, day=iso),
            timed("Dinner at Fausto", 19, 21, day=iso),
        ]
    )
    google_calendar.sync_calendar(db)

    row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == day))
    assert row.block_type == "booked"
    _cleanup(db, day)


# ── Several calendars ────────────────────────────────────────────────────────


def test_two_calendars_merge_into_one_row_per_day(db, stub_calendars):
    """Both of you have something that Thursday. It's one busy evening, and the
    row says where it came from."""
    day = today_local() + timedelta(days=68)
    iso = day.isoformat()

    stub_calendars(
        {
            "alex": [timed("Client thing", 19, 21, day=iso)],
            "sam": [timed("Book club", 19, 21, day=iso)],
        }
    )
    result = google_calendar.sync_calendar(db)
    assert result.ok
    assert result.created == 1
    assert "2 calendars" in result.message

    row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == day))
    assert row.block_type == "busy"
    assert row.origins_list == ["Alex", "Sam"]
    _cleanup(db, day)


def test_the_stronger_claim_wins_the_label_across_calendars(db, stub_calendars):
    """Her 'maybe' travel day and your actual reservation land on one row: the
    booking wins the label, but both calendars are credited."""
    day = today_local() + timedelta(days=69)
    iso = day.isoformat()

    stub_calendars(
        {
            "sam": [all_day("Arrive from Riverton", iso, (day + timedelta(days=1)).isoformat())],
            "alex": [timed("Dinner at Borgo", 19, 21, day=iso)],
        }
    )
    google_calendar.sync_calendar(db)

    row = db.scalar(select(CalendarBlock).where(CalendarBlock.date == day))
    assert row.block_type == "booked"
    assert row.label == "Dinner at Borgo"
    assert sorted(row.origins_list) == ["Alex", "Sam"]
    _cleanup(db, day)


def test_days_only_one_calendar_knows_about_are_credited_to_it(db, stub_calendars):
    first = today_local() + timedelta(days=70)
    second = today_local() + timedelta(days=71)

    stub_calendars(
        {
            "alex": [timed("Yours", 19, 21, day=first.isoformat())],
            "sam": [timed("Hers", 19, 21, day=second.isoformat())],
        }
    )
    google_calendar.sync_calendar(db)

    rows = {
        row.date: row
        for row in db.scalars(
            select(CalendarBlock).where(CalendarBlock.date.in_([first, second]))
        ).all()
    }
    assert rows[first].origins_list == ["Alex"]
    assert rows[second].origins_list == ["Sam"]
    _cleanup(db, first, second)


def test_one_failing_calendar_does_not_half_write_the_others(db, monkeypatch):
    """A permissions error on the second calendar must not leave the first
    calendar's day sitting in the database as if the sync succeeded."""
    day = today_local() + timedelta(days=72)
    monkeypatch.setattr(
        google_calendar,
        "read_calendars",
        lambda db=None: [{"id": "ok", "label": "Ok"}, {"id": "bad", "label": "Bad"}],
    )

    def fetch(start, end, db=None, calendar=None):
        if calendar == "bad":
            raise RuntimeError("403 insufficient permissions")
        return [timed("Something", 19, 21, day=day.isoformat())]

    monkeypatch.setattr(google_calendar, "fetch_events", fetch)

    result = google_calendar.sync_calendar(db)
    assert result.ok is False
    assert "Bad" in result.message
    assert db.scalar(select(CalendarBlock).where(CalendarBlock.date == day)) is None


def test_settings_fall_back_to_the_single_calendar_setting(db):
    """An install that predates multi-calendar keeps working untouched."""
    from app.services import settings_store

    settings_store.set_raw(db, "google_calendars", "")
    settings_store.set_raw(db, "google_calendar_id", "someone@example.com")
    db.commit()

    calendars = settings_store.get_calendars(db)
    assert calendars == [{"id": "someone@example.com", "label": "Primary"}]
    assert settings_store.get_write_calendar_id(db) == "someone@example.com"


def test_write_target_falls_back_when_it_is_not_a_synced_calendar(db):
    from app.services import settings_store

    settings_store.set_calendars(
        db, [{"id": "a@example.com", "label": "A"}, {"id": "b@example.com", "label": "B"}]
    )
    settings_store.set_raw(db, "write_calendar_id", "gone@example.com")
    db.commit()

    # Writing to a calendar that isn't being read is how holds end up
    # somewhere nobody looks.
    assert settings_store.get_write_calendar_id(db) == "a@example.com"

    settings_store.set_raw(db, "write_calendar_id", "b@example.com")
    db.commit()
    assert settings_store.get_write_calendar_id(db) == "b@example.com"

    settings_store.set_raw(db, "google_calendars", "")
    settings_store.set_raw(db, "write_calendar_id", "")
    db.commit()


def test_an_old_token_gets_a_readable_answer_from_the_picker(monkeypatch):
    """A token minted before the calendarlist scope existed still runs sync,
    holds and alarms — only the picker fails. Google's answer is a 403 about
    'insufficientPermissions'; the user should get told what to re-run, not
    have that relayed verbatim (or worse, wrapped in a 502 Cloudflare eats)."""

    class FakeList:
        def list(self, **kwargs):
            return self

        def execute(self):
            raise RuntimeError(
                '<HttpError 403 ... "Request had insufficient authentication scopes." '
                "Details: \"[{'reason': 'insufficientPermissions'}]\">"
            )

    class FakeService:
        def calendarList(self):
            return FakeList()

    monkeypatch.setattr(google_calendar, "_service", lambda: FakeService())

    with pytest.raises(google_calendar.GoogleCalendarError) as excinfo:
        google_calendar.list_available_calendars()

    message = str(excinfo.value)
    assert "authorize.py" in message
    assert "keep working" in message


def test_scopes_include_the_calendar_list():
    """Regression for the deploy that found this: calendar.events alone can
    read and write events but cannot list the account's calendars."""
    assert "https://www.googleapis.com/auth/calendar.events" in google_calendar.SCOPES
    assert any("calendarlist" in scope for scope in google_calendar.SCOPES)


def test_sync_reports_failure_instead_of_raising(db, monkeypatch):
    def boom(start, end, db=None, calendar=None):
        raise RuntimeError("quota exceeded")

    monkeypatch.setattr(google_calendar, "fetch_events", boom)
    result = google_calendar.sync_calendar(db)
    assert result.ok is False
    assert "quota exceeded" in result.message


# ── Review of 2026-12-24 ─────────────────────────────────────────────────────


def _http_error(status, event_id="abc404def"):
    import httplib2
    from googleapiclient.errors import HttpError

    return HttpError(httplib2.Response({"status": status}), b"{}",
                     uri="https://www.googleapis.com/calendar/v3/calendars/primary/events/" + event_id)


class _Service:
    def __init__(self, error):
        self.error = error

    def events(self):
        return self

    def delete(self, **kwargs):
        return self

    patch = delete

    def execute(self):
        raise self.error


def test_only_googles_status_says_an_event_is_gone(monkeypatch):
    """The error's text holds the request's URL, so a 403 on an event whose id
    contains "404" was read as "already deleted" and the event was stranded."""
    import pytest

    refused = _http_error(403)
    assert "404" in str(refused)
    monkeypatch.setattr(google_calendar, "_service", lambda: _Service(refused))
    with pytest.raises(type(refused)):
        google_calendar.delete_event(None, "abc404def")
    with pytest.raises(type(refused)):
        google_calendar.patch_event(None, "abc404def", {})
    for status in (404, 410):
        monkeypatch.setattr(google_calendar, "_service", lambda s=status: _Service(_http_error(s, "abc")))
        google_calendar.delete_event(None, "abc")
        with pytest.raises(google_calendar.EventGone):
            google_calendar.patch_event(None, "abc", {})


def test_a_keyword_is_a_word_of_its_own():
    matches = google_calendar._matches
    assert not matches("company giveaway", google_calendar.BUSY_KEYWORDS)
    assert not matches("stock count at the shop", google_calendar.BOOKED_KEYWORDS)
    assert not matches("somewhere", google_calendar.BUSY_KEYWORDS)
    assert matches("away until friday", google_calendar.BUSY_KEYWORDS)
    assert matches("two weddings", google_calendar.BUSY_KEYWORDS)
    assert matches("tock: dinner for 2", google_calendar.BOOKED_KEYWORDS)


def test_the_connection_is_the_consent_not_the_hourly_refresh(monkeypatch, tmp_path):
    import json

    path = tmp_path / "token.json"
    monkeypatch.setattr(google_calendar.settings, "token_path", str(path))
    assert google_calendar.connection_id() == ""
    path.write_text(json.dumps({"token": "one", "refresh_token": "r1"}))
    first = google_calendar.connection_id()
    path.write_text(json.dumps({"token": "two", "refresh_token": "r1"}))
    assert first and google_calendar.connection_id() == first and "r1" not in first
    path.write_text(json.dumps({"token": "two", "refresh_token": "r2"}))
    assert google_calendar.connection_id() != first
