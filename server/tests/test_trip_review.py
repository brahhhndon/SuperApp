"""The pre-deploy review's findings in the places that read the trip (2026-11-11): Home and Needs-you on the
trip's own clock (H1), Money keeping overlapping trips apart (M1), search naming only what contains the words
and opening the right trip (M2), and the links in alerts, the digest and Needs-you (L5).

Run on the same two-trip-plus-Rome fixture as test_trip_consumers.py: Lisbon (Europe/Lisbon, Nov 9 to 14) is
on, Mexico City ended Nov 2.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from server.tests.test_trip_consumers import LISBON, world  # noqa: F401  (the fixture)

# 02:00 on Nov 12 in Lisbon (UTC+0 in November): day 4 of 6 there; Mexico City (UTC-6) is still on Nov 11, 20:00.
LISBON_2AM = datetime(2026, 11, 12, 2, 0, tzinfo=timezone.utc)


def freeze(monkeypatch, instant):
    from apps.trip import when

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant

    monkeypatch.setattr(when, "datetime", Frozen)


class TestHomeOnTheTripsOwnClock:
    def test_the_tile_counts_the_day_in_the_trips_own_zone(self, world, monkeypatch):
        _, client = world
        freeze(monkeypatch, LISBON_2AM)
        tile = client.get("/api/home").json()["tiles"]["trip"]
        assert tile["line"].startswith("Day 4 of 6"), tile["line"]

    def test_an_explicit_moment_is_still_the_callers(self, world, monkeypatch):
        _, client = world
        freeze(monkeypatch, LISBON_2AM)
        tile = client.get("/api/home", params={"at": "2026-11-11T12:00:00"}).json()["tiles"]["trip"]
        assert tile["line"].startswith("Day 3 of 6")


class TestNeedsYouOnTheTripsOwnClock:
    def capture(self, monkeypatch, zones):
        """Needs-you for trips in `zones` ({id: zone}) at one instant: what clock each plan and each deadline is read on."""
        from apps.trip import plan, trips, when
        from server import attention

        seen = {"built": [], "now": []}
        monkeypatch.setattr(trips, "active", lambda lead_days=0, today=None, conn=None: list(zones) if today is None else [])
        monkeypatch.setattr(when, "now", lambda trip_id=None: LISBON_2AM.astimezone(ZoneInfo(zones.get(trip_id, "America/Mexico_City"))))
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: seen["built"].append((trip_id, today)) or {"synced": False})
        monkeypatch.setattr(attention, "_trip_deadlines", lambda built, now, trip_id=None: seen["now"].append(now) or [])
        attention.trip_deadlines()
        return seen

    def test_lisbon_is_read_on_lisbons_date(self, world, monkeypatch):
        seen = self.capture(monkeypatch, {LISBON: "Europe/Lisbon"})
        assert seen["built"] == [(LISBON, date(2026, 11, 12))]
        assert seen["now"][0].hour == 2

    def test_tokyo_is_read_fifteen_hours_ahead_of_mexico_city(self, world, monkeypatch):
        seen = self.capture(monkeypatch, {"tokyo": "Asia/Tokyo", "mexico": "America/Mexico_City"})
        assert dict(seen["built"]) == {"tokyo": date(2026, 11, 12), "mexico": date(2026, 11, 11)}
        assert sorted(n.hour for n in seen["now"]) == [11, 20]

    def test_a_clock_given_is_every_trips(self, world, monkeypatch):
        from apps.trip import plan
        from server import attention

        built = []
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: built.append(today) or {"synced": False})
        attention.trip_deadlines(now=datetime(2026, 11, 11, 9, 0))
        assert built and set(built) == {date(2026, 11, 11)}


class TestTheLinksOpenTheRightTrip:
    def test_a_link_names_its_trip_once_there_is_more_than_one(self, world):
        from apps.trip import trips

        assert trips.link(LISBON, "book") == "/trip?trip={}#book".format(LISBON)
        assert trips.link(None, "book") == "/trip#book"

    def test_with_one_trip_it_is_the_plain_link_the_phone_has_always_had(self, world):
        import sqlite3

        from apps.trip import db, trips

        conn = db.connect()
        try:
            conn.execute("UPDATE trips SET hidden_at = '2026-11-01T00:00:00Z' WHERE id != ?", (LISBON,))
            conn.commit()
            assert trips.link(LISBON, "plan", conn) == "/trip#plan"
        finally:
            conn.execute("UPDATE trips SET hidden_at = NULL")
            conn.commit()
            conn.close()

    def test_an_alert_for_a_trip_names_it(self, world):
        from apps.trip import alerts

        built = {"days": [], "reminders": [{"date": "2026-11-12", "stop_id": "s1", "stop": "Hotel", "minute": 600,
                                            "kind": "cancel", "text": "Cancel", "task": True}]}
        out = alerts.due(built, date(2026, 11, 12), 600 - alerts.DEADLINE_LEAD, trip_id=LISBON)
        assert out and all(m["url"] == "/trip?trip={}#book".format(LISBON) for m in out)

    def test_needs_you_opens_its_trip(self, world):
        from server import attention

        built = {"synced": True, "reminders": [{"stop": "Hotel", "stop_id": "s1", "date": "2026-11-12", "minute": None,
                                                 "kind": "cancel", "text": "", "days_left": 0}]}
        got = attention._trip_deadlines(built, datetime(2026, 11, 12, 9, 0), LISBON)
        assert got[0]["actions"][0]["href"] == "/trip?trip={}#book".format(LISBON)


class TestSearch:
    def hits(self, client, q):
        return client.post("/api/search", json={"q": q}).json()["results"].get("trip") or []

    def test_a_trips_name_does_not_match_every_one_of_its_places(self, world):
        _, client = world
        titles = [h["title"] for h in self.hits(client, "lisbon")]
        assert titles == ["Arrive in Lisbon"]                           # a stop that says it, not every place of the trip

    def test_a_hit_opens_its_own_trip_once_there_is_more_than_one(self, world):
        _, client = world
        place = next(h for h in self.hits(client, "tasca") if h["title"] == "Tasca do Chico")
        assert place["href"] == "/trip?trip={}#explore".format(LISBON)
        stop = next(h for h in self.hits(client, "fly home"))
        assert stop["href"] == "/trip?trip={}#plan".format(LISBON)

    def test_a_trips_own_type_and_neighborhood_still_match(self, world):
        _, client = world
        assert [h["title"] for h in self.hits(client, "bairro alto")] == ["Tasca do Chico"]


class TestMoneyKeepsOverlappingTripsApart:
    def money(self, tmp_path, monkeypatch):
        from apps.money import db

        monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "money.db"))
        db.reset_for_tests() if hasattr(db, "reset_for_tests") else None
        db.migrate_only()
        return db.connect()

    def remember(self, conn, monkeypatch, listed):
        from apps.money import insights

        monkeypatch.setattr(insights, "TRIP_SOURCE", [lambda: listed])
        insights.remember_trip(conn, force=True)
        return sorted(tuple(r) for r in conn.execute("SELECT name, start, end FROM trips WHERE source = 'trip'"))

    def test_an_idea_inside_a_real_trip_does_not_replace_it(self, world, tmp_path, monkeypatch):
        conn = self.money(tmp_path, monkeypatch)
        try:
            listed = [{"name": "Lisbon", "start": "2026-12-01", "end": "2026-12-10"},
                      {"name": "Porto (idea)", "start": "2026-12-05", "end": "2026-12-08"}]
            want = [("Lisbon", "2026-12-01", "2026-12-10"), ("Porto (idea)", "2026-12-05", "2026-12-08")]
            assert self.remember(conn, monkeypatch, listed) == want
            assert self.remember(conn, monkeypatch, listed) == want          # and the next run changes nothing
        finally:
            conn.close()

    def test_a_trip_whose_dates_move_is_still_one_row(self, world, tmp_path, monkeypatch):
        conn = self.money(tmp_path, monkeypatch)
        try:
            self.remember(conn, monkeypatch, [{"name": "Lisbon", "start": "2026-12-01", "end": "2026-12-10"}])
            got = self.remember(conn, monkeypatch, [{"name": "Lisbon", "start": "2026-11-30", "end": "2026-12-10"}])
            assert got == [("Lisbon", "2026-11-30", "2026-12-10")]
        finally:
            conn.close()

    def test_a_renamed_trip_is_still_one_row(self, world, tmp_path, monkeypatch):
        conn = self.money(tmp_path, monkeypatch)
        try:
            self.remember(conn, monkeypatch, [{"name": "Lisbon", "start": "2026-12-01", "end": "2026-12-10"}])
            got = self.remember(conn, monkeypatch, [{"name": "Lisbon and Sintra", "start": "2026-12-01", "end": "2026-12-10"}])
            assert got == [("Lisbon and Sintra", "2026-12-01", "2026-12-10")]
        finally:
            conn.close()
