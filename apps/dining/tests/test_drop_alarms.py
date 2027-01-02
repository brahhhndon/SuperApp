"""Drop alarms: what gets scheduled, and — mostly — what doesn't.

A wrong alarm is worse than a missing one, so most of this file is about the
cases that must stay silent: unstarred restaurants, nights you're away, drops
that already happened, and re-runs that should change nothing.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import CalendarBlock, DropAlarm, PlannedNight, Restaurant
from app.services import drop_alarms, google_calendar

# Fixed so the seeded August/September calendar means the same thing every run.
NOW = datetime(2026, 8, 20, 12, 0)


class FakeCalendar:
    """Records writes instead of making them."""

    def __init__(self):
        self.inserted = []
        self.patched = []
        self.deleted = []
        self._next = 0

    def insert_event(self, db, body):
        self._next += 1
        event_id = "evt-{}".format(self._next)
        self.inserted.append((event_id, body))
        return event_id

    def patch_event(self, db, event_id, body):
        self.patched.append((event_id, body))

    def delete_event(self, db, event_id):
        self.deleted.append(event_id)


@pytest.fixture()
def calendar(monkeypatch):
    fake = FakeCalendar()
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    monkeypatch.setattr(google_calendar, "insert_event", fake.insert_event)
    monkeypatch.setattr(google_calendar, "patch_event", fake.patch_event)
    monkeypatch.setattr(google_calendar, "delete_event", fake.delete_event)
    return fake


@pytest.fixture()
def clean_alarms(db):
    """Alarms, sent marks and stars are global state; put them back."""
    from app.models import OwnerReleasePush

    yield
    for ledger in (DropAlarm, OwnerReleasePush):
        for row in db.scalars(select(ledger)).all():
            db.delete(row)
    for row in db.scalars(select(Restaurant).where(Restaurant.starred.is_(True))).all():
        row.starred = False
    db.commit()


def star(db, name):
    restaurant = db.scalar(select(Restaurant).where(Restaurant.name == name))
    restaurant.starred = True
    db.commit()
    return restaurant


# ── plan_alarms ──────────────────────────────────────────────────────────────


def test_nothing_is_planned_without_stars(db, clean_alarms):
    assert drop_alarms.plan_alarms(db, NOW) == []


def test_a_starred_rolling_restaurant_gets_one_alarm_per_drop(db, clean_alarms):
    star(db, "Fausto")  # rolling, 14 days out, 9:00 AM

    planned = drop_alarms.plan_alarms(db, NOW)
    assert planned

    for alarm in planned:
        assert alarm.restaurant.name == "Fausto"
        assert alarm.drop_at.hour == 9
        # A rolling drop opens exactly one night at a time.
        assert len(alarm.target_dates) == 1
        # And that night is 14 days after the drop.
        assert alarm.target_dates[0] - alarm.drop_at.date() == timedelta(days=14)

    # Only drops inside the horizon.
    assert all(a.drop_at <= NOW + timedelta(days=21) for a in planned)
    assert all(a.drop_at > NOW for a in planned)


def test_busy_nights_get_no_alarm(db, clean_alarms):
    star(db, "Fausto")
    planned = drop_alarms.plan_alarms(db, NOW)
    targets = {d for alarm in planned for d in alarm.target_dates}

    blocked = {
        row.date
        for row in db.scalars(
            select(CalendarBlock).where(CalendarBlock.block_type.in_(("busy", "booked")))
        ).all()
    }
    assert targets & blocked == set()
    # The seeded "Friends in town" run is inside Fausto's reach from here.
    assert datetime(2026, 8, 25).date() not in targets


def test_maybe_nights_still_get_an_alarm(db, clean_alarms):
    """A 'maybe' is exactly the kind of night worth chasing a table for, so
    unlike busy and booked it must not suppress the alarm."""
    star(db, "Chez Ma Tante")  # rolling, 27 days

    before = {d for a in drop_alarms.plan_alarms(db, NOW) for d in a.target_dates}
    night = sorted(before)[0]

    db.add(CalendarBlock(date=night, block_type="maybe", label="Might be away", source="manual"))
    db.commit()
    try:
        after = {d for a in drop_alarms.plan_alarms(db, NOW) for d in a.target_dates}
        assert night in after
    finally:
        db.delete(db.scalar(select(CalendarBlock).where(CalendarBlock.date == night)))
        db.commit()


def test_already_planned_nights_get_no_alarm(db, clean_alarms):
    star(db, "Fausto")
    before = {d for a in drop_alarms.plan_alarms(db, NOW) for d in a.target_dates}
    victim = sorted(before)[0]

    db.add(PlannedNight(date=victim, custom_name="Already sorted"))
    db.commit()
    try:
        after = {d for a in drop_alarms.plan_alarms(db, NOW) for d in a.target_dates}
        assert victim not in after
    finally:
        row = db.scalar(select(PlannedNight).where(PlannedNight.date == victim))
        db.delete(row)
        db.commit()


def test_a_monthly_drop_is_one_alarm_for_the_whole_month(db, clean_alarms):
    """Le Bernardin's 7 AM on the 1st opens all of the following month. That's
    one alarm listing the nights, not thirty identical ones."""
    star(db, "Le Bernardin")  # monthly_1, 7:00 AM

    planned = drop_alarms.plan_alarms(db, NOW)
    assert len(planned) == 1

    alarm = planned[0]
    assert alarm.drop_at == datetime(2026, 9, 1, 7, 0)
    assert len(alarm.target_dates) > 20
    assert all(d.month == 10 for d in alarm.target_dates)
    # Seeded busy days in October are excluded even here.
    assert datetime(2026, 10, 7).date() not in alarm.target_dates
    assert "nights" in alarm.summary()


def test_closed_days_are_skipped(db, clean_alarms):
    """Le Chêne is Tue-Sat. Sunday and Monday nights never get an alarm."""
    star(db, "Le Chêne")
    targets = {d for a in drop_alarms.plan_alarms(db, NOW) for d in a.target_dates}
    assert targets
    # open_days is [2,3,4,5,6] in JS terms (Sunday = 0), i.e. Tue-Sat. In
    # Python's Monday-zero weekday() that's 1-5, so 6 (Sun) and 0 (Mon) must
    # never appear.
    assert all(d.weekday() not in (6, 0) for d in targets)


def test_the_event_body_says_what_to_do(db, clean_alarms):
    star(db, "Torrisi")  # speed 0 — gone in seconds
    alarm = drop_alarms.plan_alarms(db, NOW)[0]

    assert alarm.summary().startswith("Books open: Torrisi")
    description = alarm.description()
    assert "clears in seconds" in description
    assert "card saved" in description
    # Its unresolved 10 AM / 9 AM conflict should travel with the alarm.
    assert "⚠" in description and "9 AM" in description


# ── sync_alarms ──────────────────────────────────────────────────────────────


def test_sync_writes_events_and_is_idempotent(db, calendar, clean_alarms):
    star(db, "Fausto")

    first = drop_alarms.sync_alarms(db, NOW)
    assert first.ok
    assert first.created > 0
    assert len(calendar.inserted) == first.created

    rows = db.scalars(select(DropAlarm)).all()
    assert len(rows) == first.created
    assert all(row.calendar_event_id for row in rows)

    # Every event carries the tag that stops the next sync reading it as busy.
    for _, body in calendar.inserted:
        assert body["extendedProperties"]["private"]["dateNightTracker"] == "alarm"
        assert body["reminders"]["useDefault"] is False
        assert body["transparency"] == "transparent"

    calendar.inserted.clear()
    second = drop_alarms.sync_alarms(db, NOW)
    assert (second.created, second.updated, second.removed) == (0, 0, 0)
    assert calendar.inserted == []
    assert "up to date" in second.message


def test_a_new_booking_link_reaches_the_events_already_written(db, calendar, clean_alarms):
    """Only the nights were compared, so an alarm kept the old link after a
    place moved platform (review 2026-12-24)."""
    restaurant = star(db, "Fausto")
    before = restaurant.booking_url
    count = drop_alarms.sync_alarms(db, NOW).created
    try:
        restaurant.booking_url = "https://resy.com/cities/new-york-ny/venues/moved"
        db.commit()
        result = drop_alarms.sync_alarms(db, NOW)
        assert (result.created, result.updated) == (0, count)
        assert all("venues/moved" in str(body) for _, body in calendar.patched)
    finally:
        restaurant.booking_url = before
        db.commit()


def test_a_new_sign_in_checks_every_alarm_on_it(db, calendar, clean_alarms, monkeypatch):
    """Another account holds none of the events the ledger names, and the panel
    still said all was scheduled (review 2026-12-24)."""
    monkeypatch.setattr(google_calendar, "connection_id", lambda: "first")
    star(db, "Fausto")
    count = drop_alarms.sync_alarms(db, NOW).created
    old = {event_id for event_id, _ in calendar.inserted}
    assert drop_alarms.sync_alarms(db, NOW).updated == 0

    def gone(db_, event_id, body):
        if event_id in old:
            raise google_calendar.EventGone("not there")

    monkeypatch.setattr(google_calendar, "patch_event", gone)
    monkeypatch.setattr(google_calendar, "connection_id", lambda: "second")
    drop_alarms.sync_alarms(db, NOW)
    now = {row.calendar_event_id for row in db.scalars(select(DropAlarm)).all()}
    assert len(now) == count and not now & old
    assert "up to date" in drop_alarms.sync_alarms(db, NOW).message


def test_unstarring_removes_the_alarm_and_its_event(db, calendar, clean_alarms):
    restaurant = star(db, "Fausto")
    drop_alarms.sync_alarms(db, NOW)
    event_ids = {row.calendar_event_id for row in db.scalars(select(DropAlarm)).all()}
    assert event_ids

    restaurant.starred = False
    db.commit()

    result = drop_alarms.sync_alarms(db, NOW)
    assert result.removed == len(event_ids)
    assert set(calendar.deleted) == event_ids
    assert db.scalars(select(DropAlarm)).all() == []


def test_a_night_going_busy_updates_the_alarm(db, calendar, clean_alarms):
    """The monthly case, where one alarm covers many nights: losing one night
    rewrites the event rather than deleting it."""
    star(db, "Le Bernardin")
    drop_alarms.sync_alarms(db, NOW)

    row = db.scalars(select(DropAlarm)).one()
    before = len(row.target_dates_list)
    victim = row.target_dates_list[0]

    db.add(CalendarBlock(date=victim, block_type="busy", label="Something came up", source="manual"))
    db.commit()

    result = drop_alarms.sync_alarms(db, NOW)
    assert (result.created, result.updated, result.removed) == (0, 1, 0)
    assert len(calendar.patched) == 1

    db.expire_all()
    row = db.scalars(select(DropAlarm)).one()
    assert len(row.target_dates_list) == before - 1
    assert victim not in row.target_dates_list

    db.delete(db.scalar(select(CalendarBlock).where(CalendarBlock.date == victim)))
    db.commit()


def test_sync_without_google_says_so_and_writes_nothing(db, monkeypatch, clean_alarms):
    monkeypatch.setattr(google_calendar, "token_available", lambda: False)
    star(db, "Fausto")

    result = drop_alarms.sync_alarms(db, NOW)
    assert result.ok is False
    assert result.skipped_unauthorized is True
    assert "Authorize" in result.message
    assert db.scalars(select(DropAlarm)).all() == []


def test_a_calendar_failure_leaves_no_half_written_state(db, monkeypatch, clean_alarms):
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)

    def boom(db_, body):
        raise RuntimeError("403 rate limit")

    monkeypatch.setattr(google_calendar, "insert_event", boom)
    star(db, "Fausto")

    result = drop_alarms.sync_alarms(db, NOW)
    assert result.ok is False
    assert "403" in result.message
    # No orphan rows pointing at events that were never created.
    assert db.scalars(select(DropAlarm)).all() == []


# ── API ──────────────────────────────────────────────────────────────────────


def test_api_shows_pending_alarms_before_google_is_connected(client):
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    client.patch("/api/restaurants/{}".format(fausto["id"]), json={"starred": True})
    try:
        body = client.get("/api/alarms").json()
        assert body["starred_count"] == 1
        assert body["authorized"] is False
        assert body["alarms"] == []
        assert body["pending"], "should show what it would schedule"
        assert "Connect Google Calendar" in body["message"]

        first = body["pending"][0]
        assert first["restaurant_name"] == "Fausto"
        assert first["target_labels"]
        assert first["drop_label"]
    finally:
        client.patch("/api/restaurants/{}".format(fausto["id"]), json={"starred": False})


def test_api_alarms_carry_the_drop_as_a_utc_instant(client, db, calendar, clean_alarms):
    """2026-11-15 review: Next up read the zoneless New York `drop_at` as the phone's own
    time, an hour off in Mexico City. Each alarm, written or pending, carries the same
    moment as a UTC instant, as the Launch pad's entries do."""
    from datetime import timezone
    from zoneinfo import ZoneInfo

    ny = ZoneInfo("America/New_York")
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    client.patch("/api/restaurants/{}".format(fausto["id"]), json={"starred": True})
    try:
        pending = client.get("/api/alarms").json()["pending"]
        drop_alarms.sync_alarms(db, NOW)
        written = client.get("/api/alarms").json()["alarms"]
        assert pending and written
        for alarm in pending + written:
            at = datetime.fromisoformat(alarm["drop_at"]).replace(tzinfo=ny).astimezone(timezone.utc)
            assert alarm["drop_at_utc"] == at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    finally:
        client.patch("/api/restaurants/{}".format(fausto["id"]), json={"starred": False})


def test_api_alarms_say_which_have_a_booking_page_to_open(client, db, calendar, clean_alarms):
    """Next up offers the Launch countdown beside a release (2027-01-01). Launch leaves out a place
    with no booking link and would count down to another one, so the alarm says it has none."""
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    path = "/api/restaurants/{}".format(fausto["id"])
    client.patch(path, json={"starred": True})
    try:
        for url in ("https://resy.com/cities/ny/fausto", None):
            assert client.patch(path, json={"booking_url": url}).status_code == 200
            pending = client.get("/api/alarms").json()["pending"]
            drop_alarms.sync_alarms(db, NOW)
            written = client.get("/api/alarms").json()["alarms"]
            launch = client.get("/api/launchpad/upcoming").json()["entries"]
            assert pending and written
            assert {a["has_link"] for a in pending + written} == {bool(url)}
            assert bool([e for e in launch if e["restaurant_id"] == fausto["id"]]) == bool(url)
    finally:
        client.patch(path, json={"starred": False, "booking_url": fausto["booking_url"]})


def test_api_sync_without_google_is_a_clear_message(client):
    body = client.post("/api/alarms/sync").json()
    assert body["ok"] is False
    assert "Authorize" in body["message"]


def test_star_toggle_round_trip(client):
    torrisi = client.get("/api/restaurants", params={"q": "Torrisi"}).json()[0]
    assert torrisi["starred"] is False

    starred = client.patch("/api/restaurants/{}".format(torrisi["id"]), json={"starred": True})
    assert starred.json()["starred"] is True

    client.patch("/api/restaurants/{}".format(torrisi["id"]), json={"starred": False})


# ── The push, beside the calendar event ──────────────────────────────────────


@pytest.fixture
def planned_as_written(monkeypatch):
    """The pushes go out for what plan_alarms says is due. The classes below are about when and how often one
    is sent, so here the plan is the ledger rows each test writes, at the times it chose."""
    import json as _json
    from datetime import date

    def plan(db, now=None, person=drop_alarms.OWNER, skipped=False):
        if person != drop_alarms.OWNER:
            return []
        return [drop_alarms.DesiredAlarm(restaurant=row.restaurant, drop_at=row.drop_at, target_dates=[
            date.fromisoformat(d) for d in _json.loads(row.target_dates)]) for row in db.scalars(select(DropAlarm))]

    monkeypatch.setattr(drop_alarms, "plan_alarms", plan)


@pytest.mark.usefixtures("planned_as_written")
class TestTheSecondChannel:
    """Drop alarms have only ever reached you as Google Calendar events. That
    is the right primary channel, and it is a single point of failure this app
    cannot see the health of: an expired token, or sync never authorized, and
    the alarms are rows in a database and nothing else.
    """

    def _alarm(self, db, minutes_out, name="Torrisi"):
        from datetime import timedelta

        from app.models import DropAlarm, Restaurant
        from app.services.booking_window import now_local

        restaurant = db.scalars(select(Restaurant).where(Restaurant.name == name)).first()
        alarm = DropAlarm(
            restaurant_id=restaurant.id,
            drop_at=now_local() + timedelta(minutes=minutes_out),
            target_dates='["2026-12-01"]',
        )
        db.add(alarm)
        db.flush()
        return alarm

    def test_nothing_is_pushed_with_drop_alarms_off(self, db, clean_alarms, monkeypatch):
        """ALARMS_ENABLED=false stopped the calendar and left the pushes on (review of 2026-12-24)."""
        from core import notify

        monkeypatch.setattr(notify, "send", lambda *a, **kw: pytest.fail("pushed"))
        monkeypatch.setattr(drop_alarms.settings, "alarms_enabled", False)
        self._alarm(db, minutes_out=5)
        assert drop_alarms.push_due_alarms(db) == drop_alarms.push_partner_drops(db) == "drop alarms are disabled"

    def test_it_pushes_a_drop_that_is_about_to_happen(self, db, clean_alarms, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda title, body, **kw: (sent.append((title, body)), True)[1])
        alarm = self._alarm(db, minutes_out=5)

        message = drop_alarms.push_due_alarms(db)

        assert len(sent) == 1
        assert "Torrisi" in sent[0][0]
        assert "pushed 1" in message
        assert alarm.pushed_at is not None

    def test_it_leaves_a_drop_that_is_still_hours_away(self, db, clean_alarms, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (sent.append(a), True)[1])
        self._alarm(db, minutes_out=240)

        message = drop_alarms.push_due_alarms(db)
        assert sent == []
        assert "nothing dropping" in message

    def test_it_does_not_push_the_same_alarm_twice(self, db, clean_alarms, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (sent.append(a), True)[1])
        self._alarm(db, minutes_out=5)

        drop_alarms.push_due_alarms(db)
        drop_alarms.push_due_alarms(db)
        assert len(sent) == 1, "the same drop was announced twice"

    def test_an_undelivered_push_is_retried_rather_than_marked_sent(
            self, db, clean_alarms, monkeypatch):
        """The same rule core/notify.announce follows. A push that did not go
        out is not a push — and this one exists precisely to cover for a
        channel that failed silently."""
        from core import notify

        attempts = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (attempts.append(a), False)[1])
        alarm = self._alarm(db, minutes_out=5)

        message = drop_alarms.push_due_alarms(db)
        assert alarm.pushed_at is None
        assert "none delivered" in message
        assert "NOTIFY_URL" in message, "it should name the likely cause"

        drop_alarms.push_due_alarms(db)
        assert len(attempts) == 2, "it gave up after one failed send"

    def test_a_mark_that_cannot_be_written_sends_nothing(self, db, clean_alarms, monkeypatch):
        """The mark came after the push: with the database locked at that moment
        it was lost, and the next minute sent the same alarm again."""
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (sent.append(k), True)[1])
        self._alarm(db, minutes_out=5)
        with monkeypatch.context() as locked:
            locked.setattr(db, "commit", lambda: (_ for _ in ()).throw(RuntimeError("database is locked")))
            with pytest.raises(RuntimeError):
                drop_alarms.push_due_alarms(db)
        assert sent == []

    def test_a_drop_already_past_is_not_pushed(self, db, clean_alarms, monkeypatch):
        """A nudge for something that has already happened is worse than
        nothing: it is the alarm you get to a keyboard for too late."""
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (sent.append(a), True)[1])
        self._alarm(db, minutes_out=-30)

        drop_alarms.push_due_alarms(db)
        assert sent == []


@pytest.mark.usefixtures("planned_as_written")
class TestTheTwoReleasePushes:
    """PRODUCT.md: an urgent push at T−15 ("be ready") and at T−2 (the last
    call). Until 2026-11-06 the early one went out at T−10 under the kind
    `release-t15`, and nothing sent `release-t2` at all."""

    DROP = datetime(2026, 12, 1, 10, 0)

    def _alarm(self, db, pushed_at=None):
        restaurant = db.scalars(select(Restaurant).where(Restaurant.name == "Torrisi")).first()
        alarm = DropAlarm(restaurant_id=restaurant.id, drop_at=self.DROP,
                          target_dates='["2026-12-24", "2026-12-26"]', pushed_at=pushed_at)
        db.add(alarm)
        db.flush()
        return alarm

    @pytest.fixture
    def sent(self, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda title, body, **kw: (sent.append({"title": title, "body": body, **kw}), True)[1])
        return sent

    def at(self, minutes_before, seconds=0):
        return self.DROP - timedelta(minutes=minutes_before) + timedelta(seconds=seconds)

    def test_the_early_push_goes_at_t_minus_15_not_10(self, db, clean_alarms, sent):
        alarm = self._alarm(db)
        drop_alarms.push_due_alarms(db, now=self.at(16))
        assert sent == [], "a minute early"

        drop_alarms.push_due_alarms(db, now=self.at(15))
        assert [s["kind"] for s in sent] == ["release-t15"]
        assert sent[0]["title"] == "Be ready: Torrisi opens at 10:00am"
        assert "in 15 min" in sent[0]["body"]
        assert "Thu Dec 24, Sat Dec 26" in sent[0]["body"]
        assert alarm.pushed_at == self.at(15)
        assert drop_alarms.PUSH_LEAD_MINUTES == 15

    def test_the_last_call_goes_at_t_minus_2_once(self, db, clean_alarms, sent):
        alarm = self._alarm(db)
        drop_alarms.push_due_alarms(db, now=self.at(15))
        for minutes in (14, 10, 5, 3):
            drop_alarms.push_due_alarms(db, now=self.at(minutes))
        assert [s["kind"] for s in sent] == ["release-t15"], "nothing between the two"

        drop_alarms.push_due_alarms(db, now=self.at(2))
        assert [s["kind"] for s in sent] == ["release-t15", "release-t2"]
        assert sent[1]["title"] == "Torrisi opens in 2 min"
        assert alarm.pushed_t2_at == self.at(2)

        drop_alarms.push_due_alarms(db, now=self.at(1))
        drop_alarms.push_due_alarms(db, now=self.at(0, seconds=-5))
        assert len(sent) == 2, "the last call was sent twice"

    def test_a_tick_a_moment_late_still_says_two_minutes(self, db, clean_alarms, sent):
        self._alarm(db, pushed_at=self.at(15))
        drop_alarms.push_due_alarms(db, now=self.at(2, seconds=1))
        assert sent[0]["title"] == "Torrisi opens in 2 min"

    def test_an_alarm_told_early_under_the_old_timing_is_not_told_early_again(
            self, db, clean_alarms, sent):
        """Deployed with alarms already pushed at T−10: `pushed_at` keeps its
        meaning, so they get their last call and nothing else."""
        self._alarm(db, pushed_at=self.at(10))
        drop_alarms.push_due_alarms(db, now=self.at(9))
        assert sent == []
        drop_alarms.push_due_alarms(db, now=self.at(2))
        assert [s["kind"] for s in sent] == ["release-t2"]

    def test_a_missed_early_push_is_not_sent_beside_the_last_call(self, db, clean_alarms, sent):
        """The server was down at T−15. "Be ready" next to "now" is noise."""
        alarm = self._alarm(db)
        drop_alarms.push_due_alarms(db, now=self.at(2))
        assert [s["kind"] for s in sent] == ["release-t2"]
        drop_alarms.push_due_alarms(db, now=self.at(1))
        assert len(sent) == 1
        assert alarm.pushed_at is None, "the early push did not go out, so it is not marked sent"

    def test_an_undelivered_last_call_is_retried(self, db, clean_alarms, monkeypatch):
        from core import notify

        attempts = []
        monkeypatch.setattr(notify, "send", lambda *a, **k: (attempts.append(k["kind"]), False)[1])
        alarm = self._alarm(db, pushed_at=self.at(15))
        drop_alarms.push_due_alarms(db, now=self.at(2))
        drop_alarms.push_due_alarms(db, now=self.at(1))
        assert attempts == ["release-t2", "release-t2"]
        assert alarm.pushed_t2_at is None

    def test_each_push_is_its_own_notification(self, db, clean_alarms, sent):
        """One tag per alarm and kind: two drops in the same minute must not
        replace each other on the phone, and the last call must arrive as a
        new notification, not a quiet replacement of "be ready"."""
        alarm = self._alarm(db)
        drop_alarms.push_due_alarms(db, now=self.at(15))
        drop_alarms.push_due_alarms(db, now=self.at(2))
        assert [s["tag"] for s in sent] == [
            "{}-o{}-{}".format(kind, alarm.restaurant_id, int(self.DROP.timestamp()))
            for kind in ("release-t15", "release-t2")]
        assert [s["url"] for s in sent] == ["/dining#board", "/dining#board?drop={}".format(alarm.restaurant_id)]
        assert all(s["title"] and s["body"] for s in sent), \
            "every push shows a notification (DESIGN §7)"

    def test_a_phone_set_to_t2_only_gets_only_the_last_call(
            self, db, clean_alarms, monkeypatch, tmp_path):
        """The real chain, notify to push, with the phone's own setting."""
        import json as _json

        from core import push

        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
        monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
        endpoint = "https://web.push.apple.com/t2"
        push.subscribe({"endpoint": endpoint, "keys": {"p256dh": "p", "auth": "a"}})
        push.set_prefs(endpoint, {"releases": "t2"})
        delivered = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: delivered.append(_json.loads(payload)) or "ok")

        alarm = self._alarm(db)
        drop_alarms.push_due_alarms(db, now=self.at(15))
        assert delivered == [] and alarm.pushed_at is None
        drop_alarms.push_due_alarms(db, now=self.at(2))
        assert [d["title"] for d in delivered] == ["Torrisi opens in 2 min"]
        assert delivered[0]["tag"].startswith("release-t2-o{}-".format(alarm.restaurant_id))


class TestOneRunAtATime:
    def test_a_run_now_during_a_tick_does_not_send_twice(self, monkeypatch):
        """`max_instances=1` covers scheduled ticks, not "Run now": two runs
        that both read an alarm as unsent would both send it."""
        from app.jobs import drop_push_job

        calls = []
        monkeypatch.setattr(drop_push_job.drop_alarms, "push_due_alarms",
                            lambda db: calls.append(1) or "pushed 1 of 1 due")
        monkeypatch.setattr(drop_push_job.drop_alarms, "push_partner_drops", lambda db: "hers")
        assert drop_push_job._running.acquire(blocking=False)
        try:
            assert drop_push_job.run_drop_push() == "already running"
            assert calls == []
        finally:
            drop_push_job._running.release()
        assert drop_push_job.run_drop_push() == "pushed 1 of 1 due; hers"
        assert calls == [1]


# ── Planned nights (2026-11-14) ──────────────────────────────────────────────
#
# Planning a night before its drop used to remove the one alarm that night
# needed: every non-cancelled planned night was skipped. Only a booked night
# should clear it, and the planned restaurant's own drop should be armed even
# when it is not starred.


class TestPlannedNights:
    # Torrisi is rolling, 30 days out at 10:00. A night 35 days on drops on
    # Aug 25 at 10:00, inside the 21-day horizon from NOW.
    NIGHT = NOW.date() + timedelta(days=35)

    @pytest.fixture
    def torrisi(self, db, clean_alarms):
        row = db.scalar(select(Restaurant).where(Restaurant.name == "Torrisi"))
        assert row.starred is False
        return row

    @pytest.fixture
    def plan(self, db):
        made = []

        def make(restaurant=None, **over):
            row = PlannedNight(date=self.NIGHT, restaurant_id=restaurant.id if restaurant else None, **over)
            db.add(row)
            db.commit()
            made.append(row)
            return row

        yield make
        for row in made:
            db.delete(row)
        for row in db.scalars(select(CalendarBlock).where(CalendarBlock.date == self.NIGHT)).all():
            db.delete(row)
        db.commit()

    def alarms_for(self, db, name):
        return [a for a in drop_alarms.plan_alarms(db, NOW) if a.restaurant.name == name]

    def test_a_planned_night_not_booked_gets_its_restaurants_alarm_unstarred(self, db, torrisi, plan):
        assert self.alarms_for(db, "Torrisi") == []
        plan(torrisi)
        alarms = self.alarms_for(db, "Torrisi")
        assert [(a.drop_at, a.target_dates) for a in alarms] == [(datetime(2026, 8, 25, 10, 0), [self.NIGHT])]

    def test_a_starred_place_keeps_the_alarm_once_the_night_is_planned(self, db, torrisi, plan):
        star(db, "Torrisi")
        assert self.NIGHT in {d for a in self.alarms_for(db, "Torrisi") for d in a.target_dates}
        plan(torrisi)
        assert self.NIGHT in {d for a in self.alarms_for(db, "Torrisi") for d in a.target_dates}

    def test_the_hold_reading_back_as_booked_does_not_clear_it(self, db, torrisi, plan):
        """The app's own calendar hold comes back from the pull as a 'booked' block."""
        plan(torrisi)
        db.add(CalendarBlock(date=self.NIGHT, block_type="booked", label="Date night — Torrisi", source="google_sync"))
        db.commit()
        assert self.alarms_for(db, "Torrisi")

    @pytest.mark.parametrize("booked", [{"status": "confirmed"}, {"reservation_time": "19:30"}])
    def test_a_booked_night_clears_it(self, db, torrisi, plan, booked):
        star(db, "Torrisi")
        plan(torrisi, **booked)
        assert self.NIGHT not in {d for a in self.alarms_for(db, "Torrisi") for d in a.target_dates}

    def test_a_cancelled_night_is_as_if_never_planned(self, db, torrisi, plan):
        plan(torrisi, status="cancelled")
        assert self.alarms_for(db, "Torrisi") == []

    def test_other_starred_places_leave_a_night_planned_elsewhere(self, db, torrisi, plan):
        star(db, "Chez Ma Tante")  # rolling, 27 days
        before = {d for a in self.alarms_for(db, "Chez Ma Tante") for d in a.target_dates}
        assert self.NIGHT in before
        plan(torrisi)
        assert self.NIGHT not in {d for a in self.alarms_for(db, "Chez Ma Tante") for d in a.target_dates}

    def test_its_event_is_private_on_the_calendar(self, db, torrisi, plan, calendar):
        plan(torrisi, surprise=True)
        drop_alarms.sync_alarms(db, NOW)
        bodies = [body for _, body in calendar.inserted if "Torrisi" in body["summary"]]
        assert bodies and all(body["visibility"] == "private" for body in bodies)

    # The partner never reads a surprise's night: not in the alarms, the Launch
    # pad or Needs-you (all through for_viewer), nor in a release push.

    def test_a_surprise_alarm_is_the_owners_alone(self, db, torrisi, plan):
        plan(torrisi, surprise=True)
        alarms = self.alarms_for(db, "Torrisi")
        assert alarms[0].surprise_dates == [self.NIGHT]
        assert drop_alarms.for_viewer(alarms, partner=False) == alarms
        assert drop_alarms.for_viewer(alarms, partner=True) == []

    def test_a_shared_alarm_loses_only_the_surprise_night_for_her(self, db, plan):
        """Le Bernardin's monthly drop opens all of October in one alarm."""
        star(db, "Le Bernardin")
        bernardin = db.scalar(select(Restaurant).where(Restaurant.name == "Le Bernardin"))
        night = datetime(2026, 10, 9).date()
        row = PlannedNight(date=night, restaurant_id=bernardin.id, surprise=True)
        db.add(row)
        db.commit()
        try:
            alarm = self.alarms_for(db, "Le Bernardin")[0]
            assert night in alarm.target_dates
            hers = drop_alarms.for_viewer([alarm], partner=True)[0]
            assert night not in hers.target_dates and len(hers.target_dates) == len(alarm.target_dates) - 1
        finally:
            db.delete(row)
            db.commit()

    def test_the_routes_leave_a_surprise_out_for_her(self, db, torrisi, plan, monkeypatch):
        from core import access

        from app.routers import alarms as alarms_router

        monkeypatch.setattr(drop_alarms, "now_local", lambda: NOW)
        monkeypatch.setattr(alarms_router, "now_local", lambda: NOW)
        night = plan(torrisi, surprise=True)
        db.add(DropAlarm(restaurant_id=torrisi.id, drop_at=datetime(2026, 8, 25, 10, 0),
                         target_dates='["{}"]'.format(self.NIGHT.isoformat())))
        db.commit()

        mine = alarms_router.list_alarms(db)
        assert [a.restaurant_name for a in mine.alarms] == ["Torrisi"]
        assert "Torrisi" in [a.restaurant_name for a in mine.pending]
        assert "Torrisi" in [e.restaurant_name for e in alarms_router.launchpad_upcoming(db, limit=50).entries]

        token = access.set_viewer(access.PARTNER)
        try:
            hers = alarms_router.list_alarms(db)
            pad = alarms_router.launchpad_upcoming(db, limit=50)
            nxt = alarms_router.launchpad_next(db)
        finally:
            access.reset_viewer(token)
        seen = str(hers.model_dump() if hasattr(hers, "model_dump") else hers.dict()) + str(pad) + str(nxt)
        assert "Torrisi" not in seen and self.NIGHT.isoformat() not in seen
        # Her panel is her own drops (2026-11-14): none starred, so idle, as it
        # would be with no surprise at all. It says nothing of his.
        assert hers.idle is True and hers.alarms == [] and hers.can_sync is False
        assert night.id


class TestTheDropPathSaysWhenItIsIdle:
    def test_nothing_starred_or_planned_is_idle_and_says_so(self, db, clean_alarms):
        from app.routers import alarms as alarms_router

        status = alarms_router.list_alarms(db)
        assert status.idle is True
        assert "Nothing is starred or planned" in status.message

    def test_a_star_is_not_idle(self, db, clean_alarms):
        from app.routers import alarms as alarms_router

        star(db, "Torrisi")
        assert alarms_router.list_alarms(db).idle is False

    def test_a_planned_night_is_not_idle(self, db, clean_alarms):
        from app.routers import alarms as alarms_router
        from app.services.booking_window import now_local

        torrisi = db.scalar(select(Restaurant).where(Restaurant.name == "Torrisi"))
        row = PlannedNight(date=now_local().date() + timedelta(days=35), restaurant_id=torrisi.id)
        db.add(row)
        db.commit()
        try:
            assert alarms_router.list_alarms(db).idle is False
        finally:
            db.delete(row)
            db.commit()


@pytest.mark.usefixtures("planned_as_written")
class TestSurprisePushes:
    DROP = datetime(2026, 12, 1, 10, 0)

    @pytest.fixture
    def surprise(self, db):
        row = PlannedNight(date=datetime(2026, 12, 24).date(), custom_name="x", surprise=True)
        db.add(row)
        db.commit()
        yield row
        db.delete(row)
        db.commit()

    @pytest.fixture
    def sent(self, monkeypatch):
        from core import notify, push

        seen = {"notify": [], "partner": []}
        monkeypatch.setattr(notify, "send", lambda title, body, **kw: (seen["notify"].append({"title": title, "body": body, **kw}), True)[1])
        monkeypatch.setattr(push, "send", lambda title, body, **kw: seen["partner"].append({"title": title, "body": body, **kw}) or {"sent": 1})
        return seen

    def _alarm(self, db, dates):
        restaurant = db.scalars(select(Restaurant).where(Restaurant.name == "Torrisi")).first()
        alarm = DropAlarm(restaurant_id=restaurant.id, drop_at=self.DROP, target_dates=dates)
        db.add(alarm)
        db.flush()
        return alarm

    def test_a_surprise_only_push_goes_to_the_owner_alone(self, db, clean_alarms, surprise, sent):
        self._alarm(db, '["2026-12-24"]')
        drop_alarms.push_due_alarms(db, now=self.DROP - timedelta(minutes=15))
        assert [s.get("person") for s in sent["notify"]] == ["owner"]
        assert sent["partner"] == []

    def test_his_alarm_with_a_surprise_night_in_it_sends_her_nothing(self, db, clean_alarms, surprise, sent):
        """Until 2026-11-14 she got his push without the surprise's night. A star of
        his can be the start of a surprise not planned yet, so his are his alone."""
        self._alarm(db, '["2026-12-24", "2026-12-26"]')
        drop_alarms.push_due_alarms(db, now=self.DROP - timedelta(minutes=15))
        assert sent["notify"][0]["person"] == "owner" and "Dec 24" in sent["notify"][0]["body"]
        assert sent["partner"] == []

    def test_an_ordinary_push_of_his_is_his_alone(self, db, clean_alarms, sent):
        self._alarm(db, '["2026-12-26"]')
        drop_alarms.push_due_alarms(db, now=self.DROP - timedelta(minutes=15))
        assert sent["notify"][0]["person"] == "owner" and sent["partner"] == []

    def test_the_last_call_opens_the_launch_pad_on_that_restaurant(self, db, clean_alarms, sent):
        alarm = self._alarm(db, '["2026-12-26"]')
        drop_alarms.push_due_alarms(db, now=self.DROP - timedelta(minutes=2))
        assert sent["notify"][0]["url"] == "/dining#board?drop={}".format(alarm.restaurant_id)


# ── Review 2026-12-23, 2.3 ───────────────────────────────────────────────────


class TestOnlyRealDropsAlert:
    """No release rule, a skip, and a stale ledger each used to wake someone for nothing."""

    @pytest.fixture
    def sent(self, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send", lambda title, body, **kw: (sent.append((kw["kind"], title)), True)[1])
        return sent

    @pytest.fixture
    def captured(self, db):
        """A place as Quick capture or Notion leaves it: starred, rolling, nothing else known."""
        row = Restaurant(name="ZZ Captured", drop_type="rolling", starred=True)
        db.add(row)
        db.commit()
        yield row
        db.delete(row)
        db.commit()

    @pytest.fixture
    def fausto(self, db, clean_alarms):
        from app.models import BoardTarget, OwnerReleasePush

        row = star(db, "Fausto")                    # rolling, 14 days out, 9:00 AM
        kept = row.drop_hour
        yield row
        row.drop_hour = kept
        for model in (BoardTarget, OwnerReleasePush):
            for made in db.scalars(select(model)).all():
                db.delete(made)
        db.commit()

    @pytest.mark.parametrize("fields", (
        {}, {"days_out": 14}, {"drop_hour": 9}, {"drop_type": None, "drop_hour": 9}, {"drop_type": "monthly_1"}))
    def test_a_place_with_no_release_rule_has_no_alarm(self, db, clean_alarms, captured, fields):
        for name, value in fields.items():
            setattr(captured, name, value)
        db.commit()
        assert [a for a in drop_alarms.plan_alarms(db, NOW) if a.restaurant.id == captured.id] == []

    def test_a_midnight_release_is_a_rule(self, db, clean_alarms, captured):
        captured.days_out, captured.drop_hour = 14, 0
        db.commit()
        assert any(a.restaurant.id == captured.id for a in drop_alarms.plan_alarms(db, NOW))

    def test_the_board_says_so_once(self, db, clean_alarms, captured):
        from app.services import board

        whole = board.board(db, NOW)
        assert not any(t["restaurant_id"] == captured.id for t in whole["targets"])
        mine = [r for r in whole["unknown_rules"] if r["restaurant_id"] == captured.id]
        assert mine == [{"restaurant_id": captured.id, "restaurant_name": "ZZ Captured",
                         "problem": "No release time on file."}]
        assert not any(r["restaurant_id"] == captured.id for r in board.board(db, NOW, partner=True)["unknown_rules"])

    def test_a_skipped_drop_loses_its_event_and_its_pushes(self, db, calendar, fausto, sent):
        from app.models import BoardTarget
        from app.services import board

        first = drop_alarms.plan_alarms(db, NOW)[0]
        drop_alarms.sync_alarms(db, NOW)
        db.add(BoardTarget(person="owner", restaurant_id=fausto.id, drop_at=first.drop_at, skipped=True))
        db.commit()

        assert first.key not in {a.key for a in drop_alarms.plan_alarms(db, NOW)}
        assert drop_alarms.sync_alarms(db, NOW).removed == 1 and len(calendar.deleted) == 1
        for minutes in (15, 2):
            drop_alarms.push_due_alarms(db, first.drop_at - timedelta(minutes=minutes))
        assert sent == []
        assert any(t["drop_at"] == first.drop_at.isoformat() for t in board.board(db, NOW)["skipped"])   # the way back

    @pytest.mark.parametrize("surprise", (False, True))
    def test_planning_a_night_ends_the_skip_that_would_silence_it(self, db, client, fausto, surprise):
        """Skipped as a starred drop, then a night planned there: it had no event and no push (2026-12-23)."""
        from app.models import BoardTarget

        first = drop_alarms.plan_alarms(db)[0]
        night = first.target_dates[0]
        for person in ("owner", "partner"):
            db.add(BoardTarget(person=person, restaurant_id=fausto.id, drop_at=first.drop_at, skipped=True))
        db.commit()
        made = client.post("/api/planned-nights", json={
            "date": night.isoformat(), "restaurant_id": fausto.id, "surprise": surprise})
        assert made.status_code == 201
        url = "/api/planned-nights/{}".format(made.json()["id"])
        try:
            db.expire_all()
            assert first.key in {a.key for a in drop_alarms.plan_alarms(db)}
            left = {r.person for r in db.scalars(select(BoardTarget).where(BoardTarget.skipped.is_(True)))}
            assert left == ({"partner"} if surprise else set())      # hers going would tell her of it
            # Skipping it again after planning holds, whatever else is edited.
            db.scalar(select(BoardTarget).where(BoardTarget.person == "owner")).skipped = True
            db.commit()
            assert client.patch(url, json={"notes": "Window table."}).status_code == 200
            db.expire_all()
            assert first.key not in {a.key for a in drop_alarms.plan_alarms(db)}
        finally:
            client.delete(url)

    def test_a_skip_and_its_undo_do_not_send_be_ready_twice(self, db, calendar, fausto, sent):
        from app.models import BoardTarget

        first = drop_alarms.plan_alarms(db, NOW)[0]
        at = lambda minutes: first.drop_at - timedelta(minutes=minutes)      # noqa: E731
        drop_alarms.sync_alarms(db, NOW)
        drop_alarms.push_due_alarms(db, at(15))
        row = BoardTarget(person="owner", restaurant_id=fausto.id, drop_at=first.drop_at, skipped=True)
        db.add(row)
        db.commit()
        drop_alarms.sync_alarms(db, at(14))
        row.skipped = False
        db.commit()
        drop_alarms.sync_alarms(db, at(13))
        drop_alarms.push_due_alarms(db, at(11))
        assert [kind for kind, _ in sent] == ["release-t15"]

    def test_her_skip_is_not_his(self, db, fausto):
        from app.models import BoardTarget

        first = drop_alarms.plan_alarms(db, NOW)[0]
        db.add(BoardTarget(person="partner", restaurant_id=fausto.id, drop_at=first.drop_at, skipped=True))
        db.commit()
        assert first.key in {a.key for a in drop_alarms.plan_alarms(db, NOW)}

    def test_an_old_ledger_row_pushes_nothing(self, db, calendar, fausto, sent):
        """Unstarred, or the hour changed, and the calendar not reconciled since (an expired token)."""
        first = drop_alarms.plan_alarms(db, NOW)[0]
        drop_alarms.sync_alarms(db, NOW)
        fausto.drop_hour = 11
        db.commit()
        drop_alarms.push_due_alarms(db, first.drop_at - timedelta(minutes=15))
        assert sent == []
        drop_alarms.push_due_alarms(db, first.drop_at.replace(hour=11) - timedelta(minutes=15))
        assert sent == [("release-t15", "Be ready: Fausto opens at 11:00am")]
        fausto.starred = False
        db.commit()
        drop_alarms.push_due_alarms(db, first.drop_at.replace(hour=11) - timedelta(minutes=2))
        assert len(sent) == 1

    def test_a_ledger_row_made_after_be_ready_does_not_send_it_again(self, db, calendar, fausto, sent):
        first = drop_alarms.plan_alarms(db, NOW)[0]
        drop_alarms.push_due_alarms(db, first.drop_at - timedelta(minutes=15))
        drop_alarms.sync_alarms(db, first.drop_at - timedelta(minutes=12))
        drop_alarms.push_due_alarms(db, first.drop_at - timedelta(minutes=10))
        assert [kind for kind, _ in sent] == ["release-t15"]


class TestAChangeReachesTheAlarmsInSeconds:
    @pytest.fixture
    def told(self, monkeypatch):
        told = []
        monkeypatch.setattr(drop_alarms, "drops_changed", lambda: told.append(1))
        return told

    @pytest.fixture
    def place(self, db):
        row = Restaurant(name="ZZ Changes", drop_type="rolling", days_out=14, drop_hour=9)
        db.add(row)
        db.commit()
        rid = row.id
        yield rid
        db.expire_all()
        row = db.get(Restaurant, rid)
        if row is not None:
            db.delete(row)
            db.commit()

    @pytest.mark.parametrize("change", ({"starred": True}, {"drop_hour": 10}, {"days_out": 21}, {"closed": True}))
    def test_an_edit_that_decides_a_drop(self, client, place, told, change):
        assert client.patch("/api/restaurants/{}".format(place), json=change).status_code == 200
        assert told == [1]

    def test_an_edit_that_does_not(self, client, place, told):
        assert client.patch("/api/restaurants/{}".format(place), json={"tip": "Sit at the bar."}).status_code == 200
        assert told == []

    def test_sync_now(self, client, told, monkeypatch):
        monkeypatch.setattr(google_calendar, "sync_calendar",
                            lambda db, lookahead_days=None: google_calendar.SyncResult(ok=True, message="Synced."))
        assert client.post("/api/calendar/sync").status_code == 200
        assert told == [1]

    def test_a_skip_and_its_undo(self, client, db, place, told, clean_alarms):
        row = db.get(Restaurant, place)
        row.starred = True
        db.commit()
        target = next(t for t in client.get("/api/board").json()["targets"] if t["restaurant_id"] == place)
        ref = {"restaurant_id": place, "drop_at": target["drop_at"]}
        for skipped in (True, False):
            assert client.patch("/api/board/target", json={**ref, "skipped": skipped}).status_code == 200
        assert told == [1, 1]
        assert client.patch("/api/board/target", json={**ref, "party": 3}).status_code == 200
        assert told == [1, 1]
