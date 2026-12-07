"""Everything that asks for "the trip" follows the current one (2026-11-11): the current trip's plan,
the trips that need something done today, the order trips are read in, and the digest and alert jobs
that loop over them. While Mexico City is the only trip they say what they always said
(server/tests/test_trip_consumers_golden.py holds that, byte for byte); these are the other cases:
none, one coming, two, overlapping, a trip that ends today, and a second trip in another time zone.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from apps.trip import alerts, digest, plan, trips, when
from apps.trip.tests.test_trip_list import B, C, D, MX, TODAY, add, conn, mexico  # noqa: F401  (the fixtures)
from core import push

PARIS_ZONE = "Europe/Paris"


def stop(conn, trip_id, page_id, name, start_utc, order=1):
    """A booked stop with a time, on a trip that has been synced."""
    conn.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES ('itinerary', ?, ?, ?, ?, ?)",
                 (page_id, "https://notion.so/" + page_id, "2026-11-01T10:00:00.000Z",
                  json.dumps({"Stop": name, "Date": {"start": start_utc}, "Order": order, "Booking": "Booked"}), trip_id))
    conn.commit()


def synced(conn, trip_id, name):
    conn.execute("INSERT INTO syncs (trip_id, ok, started_at, finished_at, trip_name) "
                 "VALUES (?, 1, '2026-11-01T09:00:00Z', '2026-11-01T09:00:05Z', ?)", (trip_id, name))
    conn.commit()


class TestTheCurrentPlan:
    def test_none_is_the_explicit_empty_answer_every_reader_already_understands(self, conn):
        mexico(conn)                                    # ended Nov 2: nothing is current on Nov 11
        out = trips.current_plan(TODAY, conn)
        assert out == {"synced": False, "no_trip": True, "today": "2026-11-11"}

    def test_the_current_trips_plan_is_the_one_built(self, conn, monkeypatch):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        asked = []
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: asked.append(trip_id) or {"synced": True})
        trips.current_plan(TODAY, conn)
        assert asked == [B]

    def test_a_trip_that_starts_later_is_current_when_nothing_is_on(self, conn, monkeypatch):
        mexico(conn)
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10")
        asked = []
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: asked.append(trip_id) or {"synced": True})
        trips.current_plan(TODAY, conn)
        assert asked == [D]

    def test_two_overlapping_trips_follow_the_one_that_began_last(self, conn, monkeypatch):
        mexico(conn, "2026-11-08", "2026-11-14")
        add(conn, B, "Lisbon", "2026-11-10", "2026-11-12")
        asked = []
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: asked.append(trip_id) or {"synced": True})
        trips.current_plan(TODAY, conn)
        assert asked == [B]

    def test_on_its_last_day_a_trip_is_still_current_and_the_day_after_it_is_not(self, conn):
        mexico(conn, "2026-11-05", "2026-11-11")
        assert trips.current_id(date(2026, 11, 11), conn) == MX
        assert trips.current_id(date(2026, 11, 12), conn) is None


class TestWhichTripsNeedSomethingToday:
    def test_a_trip_in_progress_and_one_in_its_run_up(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Kyoto", "2026-12-20", "2026-12-27")
        assert trips.active(0, TODAY, conn) == [B]
        assert trips.active(45, TODAY, conn) == [D, B]          # newest start first
        assert trips.active(30, TODAY, conn) == [B]             # Kyoto is 39 days off

    def test_a_past_trip_never_does(self, conn):
        mexico(conn)
        assert trips.active(365, TODAY, conn) == []

    def test_an_idea_and_a_trip_notion_no_longer_has_never_do(self, conn):
        mexico(conn)
        add(conn, C, "Kauai", "2026-11-10", "2026-11-20", plan=False)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14", gone_at="2026-11-10T00:00:00Z")
        assert trips.active(45, TODAY, conn) == []

    def test_a_trip_that_ends_today_still_does_and_tomorrow_it_does_not(self, conn):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-11")
        assert trips.active(0, date(2026, 11, 11), conn) == [B]
        assert trips.active(0, date(2026, 11, 12), conn) == []

    def test_each_trip_is_judged_on_its_own_clock(self, conn, monkeypatch):
        # 23:30 on Nov 12 in Mexico City is already Nov 13 in Paris: Paris's trip began, Mexico's has not.
        add(conn, B, "Paris", "2026-11-13", "2026-11-16", timezone=PARIS_ZONE)
        add(conn, D, "Oaxaca", "2026-11-13", "2026-11-16")
        instant = datetime(2026, 11, 13, 5, 30, tzinfo=timezone.utc)       # 23:30 Nov 12 at UTC-6, 06:30 Nov 13 in Paris
        monkeypatch.setattr(when, "now", lambda trip_id=None: instant.astimezone(when.zone(trip_id)))
        assert trips.active(0, None, conn) == [B]


class TestTheOrderTripsAreReadIn:
    def test_the_current_one_first_then_what_is_coming_then_the_past_newest_first(self, conn):
        mexico(conn, "2026-10-23", "2026-11-02")
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")                                 # on now
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10")                                  # coming
        add(conn, "eeeeeeee-0000-0000-0000-000000000005", "Rome", "2026-01-05", "2026-01-09")   # past, older
        ordered = trips.order(conn, TODAY)
        assert [t["name"] for t in ordered] == ["Lisbon", "Kyoto", "Mexico City", "Rome"]
        assert [t["rank"] for t in ordered] == [0, 1, 2, 2]

    def test_each_names_its_city(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        cities = {t["name"]: t["city"] for t in trips.order(conn, TODAY)}
        assert cities["Mexico City"] == "Mexico City"
        assert cities["Lisbon"] == "Lisbon"

    def test_an_idea_has_no_plan_to_read_and_is_left_out(self, conn):
        mexico(conn)
        add(conn, C, "Kauai", "2026-11-10", "2026-11-20", plan=False)
        assert [t["name"] for t in trips.order(conn, TODAY)] == ["Mexico City"]


class TestTheMorningDigestLoop:
    @pytest.fixture
    def asked(self, monkeypatch):
        seen = []
        monkeypatch.setattr(digest, "run_digest_for",
                            lambda today=None, trip_id=None, named=False: seen.append((trip_id, named)) or "ok " + trip_id[:2])
        return seen

    def test_no_trip_in_its_run_up_is_quiet_and_reads_nothing(self, conn, asked):
        mexico(conn)
        assert digest.run_digest_job(TODAY) == "no trip in its run-up"
        assert asked == []

    def test_one_trip_in_progress_is_asked_unnamed(self, conn, asked):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        assert digest.run_digest_job(TODAY) == "ok bb"
        assert asked == [(B, False)]

    def test_two_trips_in_their_windows_each_get_their_own_named_message(self, conn, asked):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Kyoto", "2026-12-20", "2026-12-27")
        assert digest.run_digest_job(TODAY) == "ok dd | ok bb"
        assert asked == [(D, True), (B, True)]

    def test_a_trip_named_is_read_whatever_the_date(self, conn, asked):
        mexico(conn)
        digest.run_digest_job(TODAY, MX)
        assert asked == [(MX, False)]

    def test_one_trips_failure_never_stops_the_others_and_makes_the_run_red(self, conn, monkeypatch):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Kyoto", "2026-12-20", "2026-12-27")
        done = []

        def run(today=None, trip_id=None, named=False):
            if trip_id == D:
                raise digest.DigestFailed("Kyoto's did not send")
            done.append(trip_id)
            return "sent"

        monkeypatch.setattr(digest, "run_digest_for", run)
        with pytest.raises(digest.DigestFailed, match="Kyoto's did not send"):
            digest.run_digest_job(TODAY)
        assert done == [B]


class TestTheMorningIsTheTripsOwn:
    """08:30 on the trip's clock, not New York's (review 2026-11-13, #18): the job runs every quarter hour and
    each trip's message goes once, on its own morning."""

    @pytest.fixture
    def at(self, monkeypatch):
        clock_ = {}
        real_zone = when.zone
        monkeypatch.setattr(when, "now", lambda trip_id=None: clock_["utc"].astimezone(real_zone(trip_id)))

        def set_utc(*parts):
            clock_["utc"] = datetime(*parts, tzinfo=timezone.utc)
        return set_utc

    @pytest.fixture
    def asked(self, monkeypatch):
        seen = []
        monkeypatch.setattr(digest, "run_digest_for",
                            lambda today=None, trip_id=None, named=False: seen.append((trip_id, today)) or "ok")
        return seen

    def test_a_tokyo_trip_hears_at_half_past_eight_in_tokyo(self, conn, at, asked):
        add(conn, B, "Tokyo", "2026-11-09", "2026-11-20", timezone="Asia/Tokyo")
        at(2026, 11, 11, 13, 30)                  # 08:30 in New York: 22:30 in Tokyo, the old send time
        assert digest.run_digest_scheduled() != "ok" and asked == []
        at(2026, 11, 11, 23, 30)                  # 08:30 on Thu Nov 12 in Tokyo
        assert digest.run_digest_scheduled() == "ok"
        assert asked == [(B, date(2026, 11, 12))]

    def test_once_a_morning_however_often_the_job_runs(self, conn, at, asked):
        add(conn, B, "Tokyo", "2026-11-09", "2026-11-20", timezone="Asia/Tokyo")
        for minute in (30, 45):
            at(2026, 11, 11, 23, minute)
            digest.run_digest_scheduled()
        at(2026, 11, 12, 0, 0)
        digest.run_digest_scheduled()
        assert len(asked) == 1
        at(2026, 11, 12, 23, 30)                  # the next morning in Tokyo
        digest.run_digest_scheduled()
        assert [d for _, d in asked] == [date(2026, 11, 12), date(2026, 11, 13)]

    def test_two_trips_each_on_their_own_morning(self, conn, at, asked):
        add(conn, B, "Tokyo", "2026-11-09", "2026-11-20", timezone="Asia/Tokyo")
        add(conn, D, "Lisbon", "2026-11-09", "2026-11-20", timezone="Europe/Lisbon")
        at(2026, 11, 11, 23, 30)
        digest.run_digest_scheduled()
        at(2026, 11, 12, 8, 30)                   # 08:30 in Lisbon (UTC+0 in November)
        digest.run_digest_scheduled()
        assert asked == [(B, date(2026, 11, 12)), (D, date(2026, 11, 12))]

    def test_after_noon_the_morning_is_over(self, conn, at, asked):
        add(conn, B, "Tokyo", "2026-11-09", "2026-11-20", timezone="Asia/Tokyo")
        at(2026, 11, 12, 3, 15)                   # 12:15 in Tokyo: the container was down all morning
        digest.run_digest_scheduled()
        assert asked == []


class TestTheAlertsLoop:
    @pytest.fixture
    def asked(self, monkeypatch):
        seen = []
        monkeypatch.setattr(alerts, "run_alerts_for",
                            lambda now=None, trip_id=None, named=False: seen.append((trip_id, named)) or "sent " + trip_id[:2])
        return seen

    def test_no_trip_in_progress_is_not_a_trip_day(self, conn, asked):
        mexico(conn)
        add(conn, D, "Kyoto", "2026-12-20", "2026-12-27")       # in its run-up, not on: no alerts yet
        assert alerts.run_alerts_job(datetime(2026, 11, 11, 12, 0)) == "not a trip day"
        assert asked == []

    def test_a_trip_named_is_read_whatever_the_date(self, conn, asked):
        mexico(conn)
        alerts.run_alerts_job(None, MX)
        assert asked == [(MX, False)]

    def test_two_trips_in_progress_are_each_asked_and_named(self, conn, asked):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Oaxaca", "2026-11-10", "2026-11-12")
        assert alerts.run_alerts_job(datetime(2026, 11, 11, 12, 0)) == "sent dd | sent bb"
        assert asked == [(D, True), (B, True)]

    def test_one_trips_failure_never_stops_the_others(self, conn, monkeypatch):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Oaxaca", "2026-11-10", "2026-11-12")
        done = []

        def run(now=None, trip_id=None, named=False):
            if trip_id == D:
                raise alerts.AlertsFailed("the push service refused")
            done.append(trip_id)
            return "sent"

        monkeypatch.setattr(alerts, "run_alerts_for", run)
        with pytest.raises(alerts.AlertsFailed, match="refused"):
            alerts.run_alerts_job(datetime(2026, 11, 11, 12, 0))
        assert done == [B]


class TestTwoTripsAtOnceEndToEnd:
    """A trip in Paris and one on Mexico City's clock, both on, at the same instant: each alerts on
    its own clock about its own stops, named, and no alert shares a dedupe key with the other's."""

    def test_each_trip_alerts_for_its_own_stops_on_its_own_clock(self, conn, monkeypatch):
        instant = datetime(2026, 11, 12, 8, 0, tzinfo=timezone.utc)     # 09:00 in Paris, 02:00 at UTC-6
        monkeypatch.setattr(when, "now", lambda trip_id=None: instant.astimezone(when.zone(trip_id)))
        add(conn, B, "Paris", "2026-11-10", "2026-11-14", timezone=PARIS_ZONE)
        mexico(conn, "2026-11-10", "2026-11-14")
        synced(conn, B, "Paris")
        synced(conn, MX, "Mexico City")
        stop(conn, B, "louvre", "Louvre", "2026-11-12T09:00:00.000Z")     # 10:00 in Paris: an hour from 09:00
        stop(conn, MX, "templo", "Templo Mayor", "2026-11-12T09:00:00.000Z")   # 03:00 at UTC-6: an hour from 02:00
        sent = []
        monkeypatch.setattr(push, "subscriptions", lambda *a, **k: [{"endpoint": "x"}])
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append((title, kw["once"])) or {"sent": 1})

        outcome = alerts.run_alerts_job()

        titles = sorted(t for t, _ in sent)
        assert titles == ["Mexico City: In an hour: Templo Mayor", "Paris: In an hour: Louvre"]
        keys = [k for _, k in sent]
        assert len(set(keys)) == 2 and all(k.startswith("stop:") for k in keys)
        assert {"stop:louvre:2026-11-12:60", "stop:templo:2026-11-12:60"} == set(keys)
        assert outcome.count("sent:") == 2

    def test_one_trip_alone_is_not_named(self, conn, monkeypatch):
        instant = datetime(2026, 11, 12, 8, 0, tzinfo=timezone.utc)
        monkeypatch.setattr(when, "now", lambda trip_id=None: instant.astimezone(when.zone(trip_id)))
        add(conn, B, "Paris", "2026-11-10", "2026-11-14", timezone=PARIS_ZONE)
        synced(conn, B, "Paris")
        stop(conn, B, "louvre", "Louvre", "2026-11-12T09:00:00.000Z")
        sent = []
        monkeypatch.setattr(push, "subscriptions", lambda *a, **k: [{"endpoint": "x"}])
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append(title) or {"sent": 1})
        alerts.run_alerts_job()
        assert sent == ["In an hour: Louvre"]

