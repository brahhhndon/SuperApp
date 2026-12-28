"""Review 2026-11-20: the Trip findings."""

from __future__ import annotations

import pytest

from apps.trip.tests.test_review_nov15_trip import PARIS, _store, paris  # noqa: F401
from apps.trip.tests.test_trip_list import add, conn  # noqa: F401

# ── #1: a flight from New York agreed with every trip in the Eastern zone ────

MIAMI = "cccccccc-0000-0000-0000-00000000000b"


@pytest.fixture
def miami(conn):
    add(conn, MIAMI, "Miami", "2026-12-10", "2026-12-14", city="Miami", timezone="America/New_York")
    return conn


class TestAFlightMatchesByItsFarEnd:
    def test_a_surprise_flight_out_of_new_york_the_day_after_miami_waits_in_the_tray(self, miami):
        row, outcome = _store(miami, "flight", {"flight_number": "AM401", "from": "JFK", "to": "MEX",
                                                 "departs": "2026-12-15T09:00", "confirmation": "S1"})
        assert outcome == "unfiled" and row["trip_id"] is None

    def test_a_flight_inside_miamis_dates_between_two_other_places_waits_in_the_tray(self, miami):
        row, outcome = _store(miami, "flight", {"flight_number": "B6123", "from": "LGA", "to": "CUN",
                                                 "departs": "2026-12-12T09:00", "confirmation": "S2"})
        assert outcome == "unfiled" and row["trip_id"] is None

    def test_the_flights_to_and_from_miami_attach(self, miami):
        _, out = _store(miami, "flight", {"flight_number": "AA1", "from": "JFK", "to": "MIA",
                                          "departs": "2026-12-10T07:00", "confirmation": "M1"})
        _, back = _store(miami, "flight", {"flight_number": "AA2", "from": "MIA", "to": "LGA",
                                           "departs": "2026-12-14T18:00", "confirmation": "M2"})
        assert (out, back) == ("attached", "attached")

    def test_a_flight_home_the_day_before_the_trip_is_not_its_way_there(self, miami):
        row, outcome = _store(miami, "flight", {"flight_number": "AA3", "from": "MIA", "to": "JFK",
                                                 "departs": "2026-12-09T18:00", "confirmation": "M3"})
        assert outcome == "unfiled" and row["trip_id"] is None

    def test_the_paris_flight_home_still_attaches_and_one_elsewhere_still_waits(self, paris):
        _, back = _store(paris, "flight", {"flight_number": "AF22", "from": "CDG", "to": "JFK",
                                           "departs": "2026-12-30T11:00", "confirmation": "P3"})
        row, away = _store(paris, "flight", {"flight_number": "OS87", "from": "VIE", "to": "JFK",
                                              "departs": "2026-12-30T11:00", "confirmation": "P4"})
        assert back == "attached" and away == "unfiled" and row["trip_id"] is None


# ── #4: a private trip's morning digest went to ntfy in full ─────────────────

class TestAPrivateDigestKeepsItsDetailOffNtfy:
    @pytest.fixture
    def posted(self, monkeypatch):
        from apps.trip import digest, outside, trips
        from apps.trip.tests.test_digest import LUCHA, plan_on
        from core import notify

        monkeypatch.setattr(notify, "listening", lambda kind=None: True)
        monkeypatch.setattr(digest.sync, "configured", lambda: {"ok": True})
        monkeypatch.setattr(digest.sync, "run", lambda **kw: None)
        monkeypatch.setattr(digest.plan, "build",
                            lambda today, **kw: {**plan_on(LUCHA), "trip": {**plan_on()["trip"], "name": "Surprise Lisbon"}})
        monkeypatch.setattr(outside, "forecast", lambda **kw: {})
        monkeypatch.setattr(outside, "weather_for", lambda iso, trip_id=None: None)
        pushed, posted = [], []
        self.phones_of = []

        def push(title, body, url, tags, kind=None, tag=None, person=None):
            pushed.append((title, body))
            self.phones_of.append(person)
            return True

        monkeypatch.setattr(notify, "_push", push)
        monkeypatch.setattr(notify, "_post", lambda title, body, *a, **k: posted.append((title, body)) or True)
        return pushed, posted, monkeypatch, trips

    def _run(self, private, posted):
        from datetime import date

        from apps.trip import digest

        pushed, out, monkeypatch, trips = posted
        monkeypatch.setattr(trips, "is_private", lambda trip_id, conn=None: private)
        assert digest.run_digest_for(date(2026, 10, 23), named=True).startswith("sent:")
        return pushed, out

    def test_a_private_trip_posts_a_plain_line_and_pushes_the_whole_message(self, posted):
        pushed, out = self._run(True, posted)
        assert out == [("Trip", "Your trip's morning message is in the app.")]
        assert "Surprise Lisbon" in pushed[0][0] and "Lucha libre" in pushed[0][1]

    @pytest.mark.parametrize("private", [True, False])
    def test_a_private_trips_message_goes_to_the_owners_phones_alone(self, posted, private):
        from core import push

        self._run(private, posted)
        assert self.phones_of == [push.OWNER if private else None]

    @pytest.mark.parametrize("fails", ["refresh", "send"])
    def test_the_jobs_own_notice_does_not_name_a_private_trip(self, posted, fails):
        """core/scheduler.py posts a failed job's words to ntfy, and a good run's after it (review, Dec 24)."""
        from datetime import date

        from core import notify

        from apps.trip import digest

        _, _, monkeypatch, trips = posted
        monkeypatch.setattr(trips, "is_private", lambda trip_id, conn=None: True)
        good = digest.run_digest_for(date(2026, 10, 23), named=True)
        if fails == "refresh":
            monkeypatch.setattr(digest, "_refresh", lambda trip: "Notion 503")
        else:
            monkeypatch.setattr(notify, "_push", lambda *a, **k: False)
            monkeypatch.setattr(notify, "_post", lambda *a, **k: False)
        with pytest.raises(digest.DigestFailed) as failed:
            digest.run_digest_for(date(2026, 10, 23), named=True)
        for words in (good, str(failed.value)):
            assert "Surprise Lisbon" not in words and "Lucha" not in words and "private trip" in words

    def test_a_shared_trip_still_posts_the_whole_message(self, posted):
        pushed, out = self._run(False, posted)
        assert out == pushed
