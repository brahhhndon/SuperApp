"""Today, Home, the brief, search, the MCP, meaning, capture, Money and the mirror follow the current
trip (2026-11-11), with two trips in the trip database: Mexico City, over since Nov 2, and Lisbon,
Nov 9 to 14. On Nov 11 Lisbon is current; on Nov 20 nothing is.

While Mexico City is the only trip all of these say what they always said:
test_trip_consumers_golden.py holds that, byte for byte.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "server") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "server"))

LISBON = "bbbbbbbb-0000-0000-0000-000000000001"
ITIN, PLACES = "b1b1b1b1-0000-0000-0000-000000000001", "b2b2b2b2-0000-0000-0000-000000000002"
ON = date(2026, 11, 11)             # Lisbon is current
AFTER = date(2026, 11, 20)          # nothing is


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("consumers2")
    values = {
        "DINING_DB_PATH": str(root / "dining.db"), "KITCHEN_DB_PATH": str(root / "kitchen.db"),
        "PUSH_DB_PATH": str(root / "push.db"), "DIGEST_DIR": str(root / "digests"),
        "SCHEDULES_DB_PATH": str(root / "schedules.db"), "TRIP_DB_PATH": str(root / "trip.db"),
        "MONEY_DB_PATH": str(root / "money.db"), "MONEY_SYNC_ENABLED": "false",
        "MIRROR_DB_PATH": str(root / "mirror.db"), "SEED_ON_STARTUP": "false", "BACKUP_ENABLED": "false",
        "MIRROR_SYNC_ENABLED": "false", "BRIEF_PUSH_ENABLED": "false", "TRIP_DIGEST_ENABLED": "false", "MODEL_CHECK_ENABLED": "false",
        "TRIP_PUSH_ALERTS_ENABLED": "false", "TRIP_WATCH_ENABLED": "false", "TRIP_FLIGHTS_ENABLED": "false",
    }
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    import main
    from apps.trip import config as trip_config
    from apps.trip import db as trip_db
    from apps.trip import scope
    from apps.trip.tests.test_golden import GUIDE_ROWS, PLACES as MX_PLACES, STOPS, _place_props

    patch = pytest.MonkeyPatch()
    patch.setattr(trip_db, "DB_PATH", str(root / "trip.db"))
    patch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    trip_config.clear_cache()
    with TestClient(main.app, headers={"X-Requested-With": "XMLHttpRequest"}) as client:
        conn = trip_db.connect()

        def page(source, pid, props, trip=scope.DEFAULT_TRIP_ID):
            conn.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES (?, ?, ?, ?, ?, ?)",
                         (source, pid, "https://notion.so/" + pid, "2026-10-20T10:00:00.000Z", json.dumps(props), trip))

        for pid, name, kind, lat, lon, extra in MX_PLACES:
            page("places", pid, _place_props(name, kind, lat, lon, extra))
        for pid, props in STOPS:
            page("itinerary", pid, props)
        for source, pid, props in GUIDE_ROWS:
            page(source, pid, props)
        conn.execute("INSERT INTO syncs (started_at, finished_at, ok, trip_name) "
                     "VALUES ('2026-10-27T09:00:00Z', '2026-10-27T09:00:05Z', 1, 'Mexico City')")
        conn.execute("UPDATE trips SET start_date = '2026-10-23', end_date = '2026-11-02' WHERE id = ?",
                     (scope.DEFAULT_TRIP_ID,))
        # Lisbon: planned, current on Nov 11. A place that shares Mexico City's "Corazón de Maguey" name
        # on purpose: asked for by name, the trip in use answers first.
        conn.execute("INSERT INTO trips (id, name, start_date, end_date, kind, timezone, itinerary_ds, places_ds, "
                     "discovered_at) VALUES (?, 'Lisbon', '2026-11-09', '2026-11-14', 'planned', 'Europe/Lisbon', ?, ?, "
                     "'2026-11-01T00:00:00Z')", (LISBON, ITIN, PLACES))
        # Rome: over, with databases of its own. Part of the history, not of the offline pack.
        conn.execute("INSERT INTO trips (id, name, start_date, end_date, kind, itinerary_ds, places_ds, discovered_at) "
                     "VALUES ('eeeeeeee-0000-0000-0000-000000000005', 'Rome', '2026-01-05', '2026-01-09', 'planned', "
                     "'e1e1e1e1-0000-0000-0000-000000000001', 'e2e2e2e2-0000-0000-0000-000000000002', '2026-01-01T00:00:00Z')")
        page("places", "tasca", {"Name": "Tasca do Chico", "Type": "Restaurants", "Neighborhood": "Bairro Alto"}, LISBON)
        page("places", "maguey-lx", {"Name": "Corazón de Maguey", "Type": "Bars & cantinas"}, LISBON)
        page("itinerary", "lx1", {"Stop": "Tasca do Chico for lunch", "Place": ["tasca"], "Order": 1, "Booking": "Booked",
                                  "Date": {"start": "2026-11-11T13:00:00.000Z"}}, LISBON)
        # A trip's dates are its itinerary's: a first and a last stop give Lisbon its six days.
        page("itinerary", "lx0", {"Stop": "Arrive in Lisbon", "Order": 1, "Date": {"start": "2026-11-09T10:00:00.000Z"}}, LISBON)
        page("itinerary", "lx2", {"Stop": "Fly home", "Order": 1, "Date": {"start": "2026-11-14T10:00:00.000Z"}}, LISBON)
        conn.execute("INSERT INTO syncs (trip_id, started_at, finished_at, ok, trip_name) VALUES (?, "
                     "'2026-11-08T09:00:00Z', '2026-11-08T09:00:05Z', 1, 'Lisbon')", (LISBON,))
        conn.commit()
        conn.close()
        yield main, client
    patch.undo()
    trip_config.clear_cache()
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


class TestToday:
    def test_the_day_follows_the_trip_that_is_on(self, world):
        _, client = world
        trip = client.get("/api/day/2026-11-11").json()["trip"]
        assert trip["name"] == "Lisbon"
        assert [s["name"] for s in trip["stops"]] == ["Tasca do Chico for lunch"]

    def test_a_day_with_no_current_trip_has_no_stops_and_no_error(self, world):
        _, client = world
        body = client.get("/api/day/2026-11-20").json()
        assert body["trip"] == {"stops": []}
        assert "trip" not in (body.get("errors") or {})

    def test_a_past_day_of_a_past_trip_still_opens(self, world):
        _, client = world
        trip = client.get("/api/day/2026-10-28").json()["trip"]
        assert trip["name"] == "Mexico City" and trip["stops"]


class TestTodaysBriefOnATripDay:
    """A day with a trip stop, and the day before one, lost Today's mode, lead
    card, brief and wrap-up: the stop's booking is a word in /api/day, and the
    brief read it as a record (Dec 23)."""

    def day(self, client, date, at):
        body = client.get("/api/day/" + date, params={"brief": "true", "at": at}).json()
        assert not (body.get("errors") or {}).get("today"), body["errors"]
        return body

    def test_a_day_with_a_stop_has_its_mode_and_the_stop_in_it(self, world):
        _, client = world
        body = self.day(client, "2026-11-11", "2026-11-11T09:00:00+00:00")
        assert body["mode"]["id"] == "travel"
        assert "Tasca do Chico for lunch" in [i["title"] for i in body["today"]["agenda"]]
        assert body["today"]["lead"]["title"] == "Tasca do Chico for lunch"

    def test_the_evening_before_a_stop_still_wraps_up(self, world):
        _, client = world
        body = self.day(client, "2026-11-10", "2026-11-10T21:00:00+00:00")
        assert body["today"]["end"]["lines"]

    def test_a_brief_that_fails_is_named_not_hidden(self, world, monkeypatch):
        from server import today_brief

        def broken(*a, **k):
            raise RuntimeError("no")

        monkeypatch.setattr(today_brief, "items", broken)
        _, client = world
        body = client.get("/api/day/2026-11-11", params={"brief": "true", "at": "2026-11-11T09:00:00+00:00"}).json()
        assert body["errors"]["today"] and "mode" not in body and body["trip"]["stops"]


class TestHome:
    def test_the_tile_is_the_current_trips(self, world):
        _, client = world
        tile = client.get("/api/home", params={"at": "2026-11-11T12:00:00"}).json()["tiles"]["trip"]
        assert tile["line"].startswith("Day 3 of 6")

    def test_with_none_the_tile_stays_and_says_so_quietly(self, world):
        _, client = world
        home = client.get("/api/home", params={"at": "2026-11-20T12:00:00"}).json()
        assert home["tiles"]["trip"] == {"line": "No trip planned", "more": "Trips live in Notion's Travel Plans",
                                         "href": "/trip", "quiet": True}
        assert home.get("trip") is None

    def test_the_tile_order_never_changes(self, world):
        _, client = world
        tiles = client.get("/api/home", params={"at": "2026-11-20T12:00:00"}).json()["tiles"]
        assert list(tiles) == ["today", "trip", "dining", "kitchen", "city", "career", "money"]


class TestTheBrief:
    def test_it_names_the_trip_that_is_on(self, world):
        _, client = world
        assert "Lisbon" in client.get("/api/brief", params={"today": "2026-11-11"}).json()["sentence"]

    def test_with_none_it_does_not_name_a_trip(self, world):
        _, client = world
        sentence = client.get("/api/brief", params={"today": "2026-11-20"}).json()["sentence"]
        assert "Lisbon" not in sentence and "Mexico" not in sentence


class TestSearch:
    def hits(self, client, q):
        return client.post("/api/search", json={"q": q}).json()["results"].get("trip") or []

    def test_the_trip_in_use_answers_first_and_every_hit_says_which_trip(self, world):
        _, client = world
        hits = self.hits(client, "maguey")
        assert [h["subtitle"] for h in hits][:2] == ["Lisbon · Bars & cantinas", "Mexico City · Restaurants"]

    def test_the_order_is_the_trip_lists_not_the_databases(self, world, monkeypatch):
        from apps.trip import trips

        _, client = world
        real = trips.order

        def mexico_first(conn, today=None):
            found = real(conn, today)
            return sorted(found, key=lambda t: t["name"] != "Mexico City")      # whatever order the list says

        monkeypatch.setattr(trips, "order", mexico_first)
        hits = self.hits(client, "maguey")
        assert [h["subtitle"] for h in hits][:2] == ["Mexico City · Restaurants", "Lisbon · Bars & cantinas"]

    def test_a_past_trips_places_are_still_found(self, world):
        _, client = world
        hits = self.hits(client, "danzantes")
        assert [h["title"] for h in hits] == ["Los Danzantes", "Dinner at Los Danzantes"]      # the place, then the stop
        assert all(h["subtitle"].startswith("Mexico City") for h in hits)

    def test_a_private_trips_places_and_stops_are_not_in_her_search(self, world):
        from apps.trip import db as trip_db
        from core import access

        main, _ = world

        def subtitles(person):
            token = access.set_viewer(person)
            try:
                hits = [h for q in ("maguey", "danzantes") for h in
                        main.search_everything(q=q, limit=20, meaning=False)["results"].get("trip") or []]
            finally:
                access.reset_viewer(token)
            return " ".join(h["subtitle"] for h in hits)

        def private(on):
            conn = trip_db.connect()
            conn.execute("UPDATE trips SET private = ? WHERE name = 'Lisbon'", (on,))
            conn.commit()
            conn.close()

        # Lisbon's is a bar and Mexico City's a restaurant: with one trip left, a hit does not say which it is from.
        assert "Bars & cantinas" in subtitles(access.PARTNER)
        private(1)
        try:
            assert "Bars & cantinas" in subtitles(access.OWNER)
            hers = subtitles(access.PARTNER)
            assert "Bars & cantinas" not in hers and "Restaurants" in hers
        finally:
            private(0)

    def test_the_limit_cuts_the_past_before_the_present(self, world):
        main, _ = world
        found = main.search_everything(q="a", limit=2, meaning=False)["results"]["trip"]
        assert found and found[0]["subtitle"].startswith("Lisbon")


class TestTheMCP:
    def test_a_place_is_the_trip_in_uses_before_a_past_trips(self, world, monkeypatch):
        from apps.trip import trips

        main, _ = world
        real = trips.order
        # On Nov 11, whatever today's clock says: Lisbon is in use and Mexico City is past.
        monkeypatch.setattr(trips, "order", lambda conn, today=None: real(conn, ON))
        assert [t["rank"] for t in trips.order(None) if t["name"] in ("Lisbon", "Mexico City")] == [0, 2]
        found = main._mcp_place("Corazón de Maguey")
        assert found["details"]["Type"] == "Bars & cantinas"                 # Lisbon's

    def test_a_place_only_a_past_trip_has_is_still_found(self, world):
        main, _ = world
        assert main._mcp_place("Los Danzantes")["name"] == "Los Danzantes"

    def test_whats_on_follows_the_current_trip(self, world):
        from server import mcp

        main, _ = world
        days = mcp.whats_on(main._mcp_reach(), {"from": "2026-11-11", "days": 1})["days"]
        assert days[0]["trip"]["name"] == "Lisbon"


class TestMeaning:
    def test_each_hit_is_labelled_with_its_own_trips_city(self, world):
        from server import meaning

        things = {t["title"]: t for t in meaning._trip() if t["title"] in ("Tasca do Chico", "Los Danzantes")}
        assert "Lisbon" in json.dumps(things["Tasca do Chico"])
        assert "Mexico City" in json.dumps(things["Los Danzantes"])
        assert "Lisbon" not in json.dumps(things["Los Danzantes"])


class TestCapture:
    def test_the_filer_is_told_the_current_trip_with_its_dates(self, world):
        from server import capture

        assert capture._trip_phrase(ON) == "their trip to Lisbon (Nov 9 - Nov 14, 2026)"

    def test_mexico_citys_own_wording_while_it_is_on(self, world):
        from server import capture

        assert capture._trip_phrase(date(2026, 10, 28)) == "their trip to Mexico City (Oct 23 - Nov 2, 2026)"

    def test_with_no_trip_it_says_a_trip_they_are_planning_and_names_nothing(self, world):
        from server import capture

        assert capture._trip_phrase(AFTER) == "a trip they are planning"
        prompt = capture.PROMPT.format(today="2026-11-20", trip=capture._trip_phrase(AFTER), capture="x")
        assert "Mexico City" not in prompt and "trip_note: something for a trip they are planning" in prompt


class TestNeedsYou:
    def test_deadlines_of_every_trip_that_needs_it_are_collected(self, world, monkeypatch):
        from apps.trip import plan, trips
        from server import attention

        def built(name, stop_id):
            return {"synced": True, "reminders": [{"stop": name, "stop_id": stop_id, "date": "2026-11-11", "minute": None,
                                                    "kind": "cancel", "text": "", "days_left": 0}]}

        monkeypatch.setattr(trips, "active", lambda lead_days=0, today=None, conn=None: ["a", "b"])
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: built("Stop " + trip_id, "s-" + trip_id))
        got = attention.trip_deadlines(now=datetime(2026, 11, 11, 9, 0))
        assert sorted(i["title"] for i in got) == ["Cancel by today: Stop a", "Cancel by today: Stop b"]
        assert len({i["id"] for i in got}) == 2

    def test_no_trip_that_needs_it_is_nothing(self, world):
        from server import attention

        assert attention.trip_deadlines(now=datetime(2026, 11, 20, 9, 0)) == []


class TestMoney:
    def test_it_is_told_every_trip_with_dates_past_ones_too(self, world):
        from server import money_trips

        known = {t["name"]: (t["start"], t["end"]) for t in money_trips.known_trips()}
        assert known["Lisbon"] == ("2026-11-09", "2026-11-14")
        assert known["Mexico City"] == ("2026-10-23", "2026-11-02")
        assert known["Rome"] == ("2026-01-05", "2026-01-09")

    def test_it_keeps_one_row_for_each(self, world, tmp_path, monkeypatch):

        from apps.money import db, insights
        from server import money_trips

        monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "money.db"))
        db.reset_for_tests() if hasattr(db, "reset_for_tests") else None
        db.migrate_only()
        conn = db.connect()
        try:
            monkeypatch.setattr(insights, "TRIP_SOURCE", [money_trips.known_trips])
            insights.remember_trip(conn, force=True)
            rows = sorted(tuple(r) for r in conn.execute("SELECT name, start, end FROM trips WHERE source = 'trip'"))
            assert rows == [("Lisbon", "2026-11-09", "2026-11-14"), ("Mexico City", "2026-10-23", "2026-11-02"),
                            ("Rome", "2026-01-05", "2026-01-09")]
        finally:
            conn.close()


class TestTheMirror:
    def test_the_trips_in_use_are_in_the_offline_pack_and_the_past_one_is_not_added(self, world):
        from core import mirror_sources

        from apps.trip import trips

        found = {s["label"]: s["data_source"] for s in mirror_sources._other_trips(ON)}
        assert set(found) == {"trip: Lisbon / Itinerary", "trip: Lisbon / Places"}
        assert found["trip: Lisbon / Itinerary"].replace("-", "") == ITIN.replace("-", "")
        assert trips.listing(ON)["current"] == LISBON


class TestWhoseClock:
    """The evening before a flight east, the trip's first day has begun over there and not here."""

    # 7:05pm on Nov 8 in New York; 12:05am on Nov 9, Lisbon's first day, in Lisbon.
    EVE = datetime(2026, 11, 9, 0, 5, tzinfo=timezone.utc)

    @pytest.fixture(autouse=True)
    def on_the_servers_zone(self, monkeypatch):
        """The server runs on New York's time (docker-compose.yml), and `astimezone()` reads the
        machine's: on GitHub's, in UTC, "here" was already the trip's day."""
        import time

        with monkeypatch.context() as patch:
            patch.setenv("TZ", "America/New_York")
            time.tzset()
            yield
        time.tzset()

    def freeze(self, monkeypatch, instant):
        import datetime as clock
        from zoneinfo import ZoneInfo

        from apps.trip import when

        class Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(instant.timestamp(), tz or ZoneInfo("America/New_York"))

        monkeypatch.setattr(when, "datetime", Frozen)
        monkeypatch.setattr(clock, "datetime", Frozen)      # main imports it as it is asked

    def test_the_evening_before_is_still_the_phones_day(self, world, monkeypatch):
        _, client = world
        self.freeze(monkeypatch, self.EVE)
        body = client.get("/api/day/2026-11-08", params={"brief": "true"}).json()
        assert body.get("mode"), "Today had no mode, brief or wrap-up"
        here = client.get("/api/home", headers={"X-Local-Day": "2026-11-08"}).json()["tiles"]["trip"]["line"]
        there = client.get("/api/home", headers={"X-Local-Day": "2026-11-09"}).json()["tiles"]["trip"]["line"]
        assert there.startswith("Day 1 of 6") and not here.startswith("Day 1")
        # From a phone that says nothing, or nonsense, the trip's clock as before.
        for headers in ({}, {"X-Local-Day": "soon"}):
            assert client.get("/api/home", headers=headers).json()["tiles"]["trip"]["line"] == there


class TestThePlanIsBuiltOnce:
    def test_for_all_of_todays_answer(self, world, monkeypatch):
        from apps.trip import plan

        _, client = world
        real, days = plan.build, []
        monkeypatch.setattr(plan, "build", lambda day, *a, **k: days.append(day) or real(day, *a, **k))
        client.get("/api/day/2026-11-11", params={"brief": "true", "at": "2026-11-11T09:00:00+00:00"})
        assert days and len(days) == len(set(days)), days

    def test_and_never_kept_past_it_or_shared_between_people(self):
        from apps.trip import trips
        from core import access

        seen = []
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(trips, "_current_plan", lambda today=None, conn=None: seen.append(access.viewer()) or {"n": len(seen)})
            day = date(2026, 11, 11)
            with trips.remembered():
                first = trips.current_plan(day)
                assert trips.current_plan(day) is first
                token = access.set_viewer(access.PARTNER)
                try:
                    assert trips.current_plan(day) is not first
                finally:
                    access.reset_viewer(token)
            assert trips.current_plan(day) is not first


class TestTheReview:
    def test_a_trip_that_has_ended_is_still_in_the_week_it_filled(self, world):
        main, _ = world
        facts = main._review_facts(date(2026, 11, 3), date(2026, 10, 26), date(2026, 12, 7))
        assert [t["name"] for t in facts["trips"]] == ["Mexico City", "Lisbon"]
        assert {"2026-10-28", "2026-11-11"} <= {d["date"] for d in facts["trip_days"]}
