"""Two trips in one snapshot (2026-11-11): each row says which trip it is, and a
sync, an edit, a research run or a calendar update for one trip can only touch
that trip's rows.

Trip A is Mexico City (the default; its databases come from `.env`). Trip B is
a second trip whose databases are in its `trips` row.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from datetime import date

import httpx
import pytest

from apps.trip import calendar_sync, edits, nearby, plan, research, scope, sync
from apps.trip import db as trip_db
from apps.trip import notion
from core import migrate

A = scope.DEFAULT_TRIP_ID
B = "bbbbbbbb-1111-2222-3333-444444444444"
A_ITIN, A_PLACES, A_PAGE = "a1a1a1a1-0000-0000-0000-000000000001", "a2a2a2a2-0000-0000-0000-000000000002", "a3a3a3a3-0000-0000-0000-000000000000"
B_ITIN, B_PLACES, B_PAGE = "b1b1b1b1-0000-0000-0000-000000000001", "b2b2b2b2-0000-0000-0000-000000000002", "b3b3b3b3-0000-0000-0000-000000000000"
TODAY = date(2026, 10, 28)


def rt(text):
    return [{"type": "text", "text": {"content": text, "link": None}, "plain_text": text, "href": None}]


def row(pid, title_prop, title, **extra):
    props = {title_prop: {"id": "title", "type": "title", "title": rt(title)}}
    props.update(extra)
    return {"object": "page", "id": pid, "url": "https://www.notion.so/" + pid, "in_trash": False,
            "last_edited_time": "2026-10-12T20:00:00.000Z", "properties": props}


def stop_row(pid, name, iso):
    return row(pid, "Stop", name, Date={"id": "d", "type": "date", "date": {"start": iso, "end": None, "time_zone": None}})


def place_row(pid, name):
    return row(pid, "Name", name)


class TwoTripsNotion:
    """A fake Notion holding both trips' databases, and a log of what was read."""

    def __init__(self, stops_a, places_a, stops_b, places_b):
        self.sources = {
            A_ITIN: (A_PAGE, stops_a), A_PLACES: (A_PAGE, places_a),
            B_ITIN: (B_PAGE, stops_b), B_PLACES: (B_PAGE, places_b),
        }
        self.names = {A_PAGE: "Mexico City", B_PAGE: "Lisbon"}
        self.queried = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/search":
            return httpx.Response(200, json={"object": "list", "results": [], "has_more": False})
        for ds, (parent, rows) in self.sources.items():
            if path == "/v1/data_sources/" + ds:
                names = sync.EXPECTED["itinerary" if ds in (A_ITIN, B_ITIN) else "places"]
                return httpx.Response(200, json={
                    "object": "data_source", "title": rt("x"),
                    "properties": {n: {"id": n, "name": n, "type": "rich_text"} for n in names},
                    "database_parent": {"type": "page_id", "page_id": parent}})
            if path == "/v1/data_sources/{}/query".format(ds):
                self.queried.append(ds)
                return httpx.Response(200, json={"object": "list", "results": rows, "has_more": False, "next_cursor": None})
        for page, name in self.names.items():
            if path == "/v1/pages/" + page:
                return httpx.Response(200, json=row(page, "Trip", name))
            if path.startswith("/v1/blocks/") and path.endswith("/children"):
                return httpx.Response(200, json={"object": "list", "has_more": False, "next_cursor": None, "results": []})
        return httpx.Response(404, json={"code": "object_not_found", "message": path})


def client_for(fake):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def two_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", A_ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", A_PLACES)
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)
    conn = trip_db.connect()
    conn.execute("INSERT INTO trips (id, name, kind, itinerary_ds, places_ds) VALUES (?, 'Lisbon', 'planned', ?, ?)",
                 (B, B_ITIN, B_PLACES))
    conn.commit()
    conn.close()
    return TwoTripsNotion(
        stops_a=[stop_row("a-s1", "Tacos", "2026-10-28T19:00:00.000Z"), stop_row("a-s2", "Rosetta", "2026-10-29T19:00:00.000Z")],
        places_a=[place_row("a-p1", "Contramar"), place_row("a-p2", "Rosetta")],
        stops_b=[stop_row("b-s1", "Pastéis de Belém", "2026-11-12T10:00:00.000Z")],
        places_b=[place_row("b-p1", "Time Out Market")])


def ids(conn, trip, source):
    return sorted(r["id"] for r in conn.execute("SELECT id FROM pages WHERE source = ? AND trip_id = ?", (source, trip)))


class TestTheDefault:
    def test_mexico_city_is_the_default_and_none_means_it(self):
        assert scope.resolve(None) == scope.resolve("") == scope.DEFAULT_TRIP_ID
        assert scope.resolve(B) == B

    def test_the_id_in_code_is_the_id_in_the_migration(self):
        sql = open(os.path.join(trip_db.MIGRATIONS_DIR, "009_trips.sql"), encoding="utf-8").read()
        assert set(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sql)) == {scope.DEFAULT_TRIP_ID}

    def test_mexico_city_keeps_its_setting_names_and_another_trip_gets_its_own(self):
        assert scope.setting_key("guide_sources") == scope.setting_key("guide_sources", A) == "guide_sources"
        assert scope.setting_key("created_stops", B) == "created_stops:" + B


class TestTheMigration:
    def test_every_existing_row_becomes_mexico_citys_and_nothing_is_lost(self, tmp_path):
        """009 on a database that held Mexico City's trip, as the live one does."""
        before = tmp_path / "before"
        before.mkdir()
        for name in sorted(os.listdir(trip_db.MIGRATIONS_DIR)):
            if name < "009":
                shutil.copy(os.path.join(trip_db.MIGRATIONS_DIR, name), before / name)
        conn = sqlite3.connect(str(tmp_path / "old.db"))
        conn.row_factory = sqlite3.Row
        migrate.run(conn, str(before))
        for i in range(83):
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', ?, NULL, NULL, '{}')", ("s%d" % i,))
        for i in range(877):
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('places', ?, NULL, NULL, '{}')", ("p%d" % i,))
        conn.execute("INSERT INTO syncs (ok, finished_at, missing_properties) VALUES (1, '2026-10-18T10:00:00Z', '[]')")
        conn.execute("INSERT INTO research_runs (kind, state) VALUES ('hours', 'done')")
        conn.execute("INSERT INTO findings (run_id, kind, subject, name, status) VALUES (1, 'hours', 'p1', 'x', 'confirmed')")
        conn.execute("INSERT INTO calendar_events (key, event_id, digest) VALUES ('stop:s1', 'e', 'd')")
        conn.commit()

        # 009 is the first thing applied; a later migration (010's trip settings) may follow it.
        applied = migrate.run(conn, trip_db.MIGRATIONS_DIR)
        assert applied[0] == "009_trips.sql" and applied[1:] == [n for n in applied[1:] if n > "009"]
        for table, want in [("pages", 960), ("syncs", 1), ("research_runs", 1), ("findings", 1), ("calendar_events", 1)]:
            n, mexico = conn.execute("SELECT COUNT(*), SUM(trip_id = ?) FROM {}".format(table), (A,)).fetchone()
            assert (n, mexico) == (want, want), table
        assert [tuple(r) for r in conn.execute("SELECT source, COUNT(*) FROM pages GROUP BY source ORDER BY source")] \
            == [("itinerary", 83), ("places", 877)]
        assert [tuple(r) for r in conn.execute("SELECT id, name, kind FROM trips")] == [(A, "Mexico City", "planned")]
        conn.close()


class TestASyncOfOneTripNeverTouchesAnother:
    def test_each_trip_syncs_into_its_own_rows(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        assert ids(conn, A, "itinerary") == ["a-s1", "a-s2"] and ids(conn, A, "places") == ["a-p1", "a-p2"]
        assert ids(conn, B, "itinerary") == ["b-s1"] and ids(conn, B, "places") == ["b-p1"]
        conn.close()

    def test_a_row_taken_out_of_one_trip_leaves_the_other_whole(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        # Mexico City loses a stop and a place in Notion, and is read again.
        two_trips.sources[A_ITIN] = (A_PAGE, two_trips.sources[A_ITIN][1][:1])
        two_trips.sources[A_PLACES] = (A_PAGE, [])
        result = sync.run(client_for(two_trips))
        conn = trip_db.connect()
        assert ids(conn, A, "itinerary") == ["a-s1"] and ids(conn, A, "places") == []
        assert ids(conn, B, "itinerary") == ["b-s1"] and ids(conn, B, "places") == ["b-p1"]
        assert result["last_success"]["changes"]["itinerary"]["removed"] == 1
        # And the other way round: Lisbon emptied, Mexico City as it is.
        two_trips.sources[B_ITIN] = (B_PAGE, [])
        sync.run(client_for(two_trips), trip_id=B)
        assert ids(conn, B, "itinerary") == [] and ids(conn, A, "itinerary") == ["a-s1"]
        conn.close()

    def test_the_changes_and_the_first_sync_are_each_trips_own(self, two_trips):
        a = sync.run(client_for(two_trips))
        b = sync.run(client_for(two_trips), trip_id=B)
        assert a["last_success"]["changes"]["first"] is True
        # Mexico City was read before, but Lisbon never was: its first sync is its first.
        assert b["last_success"]["changes"]["first"] is True
        assert b["last_success"]["changes"]["itinerary"] == {"added": 1, "changed": 0, "removed": 0}
        again = sync.run(client_for(two_trips), trip_id=B)
        assert again["last_success"]["changes"]["first"] is False

    def test_the_log_of_syncs_is_kept_per_trip(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        assert [r["trip_id"] for r in conn.execute("SELECT trip_id FROM syncs ORDER BY id")] == [A, B, B]
        assert sync.last(conn, A)["last_success"]["id"] == 1
        assert sync.last(conn, B)["last_success"]["id"] == 3
        assert sync.last(conn)["last_success"]["id"] == 1               # none named: Mexico City's
        assert "trip_id" not in sync.last(conn, B)["last_success"]        # the payload is as it was
        conn.close()

    def test_a_trip_without_databases_says_so_and_reads_nothing(self, two_trips):
        conn = trip_db.connect()
        conn.execute("INSERT INTO trips (id, name, kind) VALUES ('c-idea', 'Paris', 'idea')")
        conn.commit()
        conn.close()
        with pytest.raises(notion.NotionError, match="Itinerary|itinerary"):
            sync.run(client_for(two_trips), trip_id="c-idea")
        with pytest.raises(notion.NotionError, match="trips row"):
            sync.run(client_for(two_trips), trip_id="never-heard-of")
        assert two_trips.queried == []

    def test_mexico_citys_env_ids_for_the_guide_are_not_another_trips(self, two_trips, monkeypatch):
        monkeypatch.setenv("TRIP_NOTION_DAYS", "d" * 32)
        a = sync.find_guide(client_for(two_trips), A_PAGE, None, trip_id=A)
        b = sync.find_guide(client_for(two_trips), B_PAGE, None, trip_id=B)
        assert a["days"] == {"id": notion.normalize_id("d" * 32), "how": "env"}
        assert "error" in b["days"]

    def test_where_each_trip_found_its_guide_is_kept_under_its_own_name(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        keys = {r["key"] for r in conn.execute("SELECT key FROM settings WHERE key LIKE 'guide_sources%'")}
        assert keys == {"guide_sources", "guide_sources:" + B}
        conn.close()


class TestEachTripsPlanIsItsOwn:
    def test_the_plan_of_one_trip_holds_only_its_stops_and_places(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        mexico = plan.build(TODAY)
        explicit = plan.build(TODAY, trip_id=A)
        lisbon = plan.build(TODAY, trip_id=B)
        names = lambda p: sorted(s["name"] for d in p["days"] for s in d["stops"])
        assert names(mexico) == names(explicit) == ["Rosetta", "Tacos"]
        assert names(lisbon) == ["Pastéis de Belém"]
        assert mexico["sync"]["last_success"]["trip_name"] == "Mexico City"
        assert lisbon["sync"]["last_success"]["trip_name"] == "Lisbon"

    def test_a_trip_never_read_is_not_synced_whoever_else_was(self, two_trips):
        sync.run(client_for(two_trips))
        assert plan.build(TODAY, trip_id=B)["synced"] is False

    def test_the_map_and_search_are_one_trips_places(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        for trip, count in ((A, 0), (B, 0)):
            assert nearby.map_places(TODAY, 600, conn=conn, trip_id=trip)["places"] == []   # no coordinates in these rows
        conn.execute("UPDATE pages SET props = ? WHERE id = 'b-p1'",
                     (json.dumps({"Name": "Time Out Market", "Location": {"lat": 38.7, "lon": -9.1}}),))
        conn.execute("UPDATE pages SET props = ? WHERE id = 'a-p1'",
                     (json.dumps({"Name": "Contramar", "Location": {"lat": 19.4, "lon": -99.1}}),))
        conn.commit()
        assert [p["name"] for p in nearby.map_places(TODAY, 600, conn=conn, trip_id=B)["places"]] == ["Time Out Market"]
        assert [p["name"] for p in nearby.map_places(TODAY, 600, conn=conn)["places"]] == ["Contramar"]
        assert nearby.search(38.7, -9.1, TODAY, 600, conn=conn, trip_id=B)["places"][0]["name"] == "Time Out Market"
        conn.close()


class TestResearchIsPerTrip:
    def test_findings_and_the_latest_run_are_each_trips(self, two_trips):
        conn = trip_db.connect()
        for run, trip in ((1, A), (2, B)):
            conn.execute("INSERT INTO research_runs (id, kind, state, trip_id) VALUES (?, 'hours', 'done', ?)", (run, trip))
            research._store(conn, run, {"kind": "hours", "subject": "p" + trip[:1], "name": trip[:1], "status": "confirmed"}, trip)
        conn.commit()
        assert list(research.latest_findings(conn, A)["hours"]) == ["p8"]
        assert list(research.latest_findings(conn, B)["hours"]) == ["pb"]
        assert research.status(trip_id=A)["hours"]["id"] == 1 and research.status(trip_id=B)["hours"]["id"] == 2
        assert "trip_id" not in research.status(trip_id=A)["hours"]
        assert "trip_id" not in research.latest_findings(conn, A)["hours"]["p8"]
        conn.close()

    def test_an_events_run_replaces_only_its_own_trips_events(self, two_trips, monkeypatch):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        for run, trip in ((1, A), (2, B)):
            conn.execute("INSERT INTO research_runs (id, kind, state, trip_id) VALUES (?, 'events', 'done', ?)", (run, trip))
            research._store(conn, run, {"kind": "event", "subject": "e-" + trip[:1], "name": "event " + trip[:1],
                                        "status": "found", "detail": json.dumps({"event": {"date": "2026-11-12"}})}, trip)
        conn.commit()
        conn.close()
        newer = {"kind": "event", "subject": "e-new", "name": "new b", "status": "found",
                 "detail": json.dumps({"event": {"date": "2026-11-13"}})}
        monkeypatch.setattr(research, "find_events", lambda start, end, stops, cfg=None: [newer])
        conn = trip_db.connect()
        conn.execute("INSERT INTO research_runs (id, kind, trip_id) VALUES (3, 'events', ?)", (B,))
        conn.commit()
        conn.close()
        research.run_events(3, TODAY, B)
        conn = trip_db.connect()
        assert [e["subject"] for e in research.latest_findings(conn, B)["events"]] == ["e-new"]
        assert [e["subject"] for e in research.latest_findings(conn, A)["events"]] == ["e-8"]
        conn.close()

    def test_candidates_are_one_trips_stops(self, two_trips):
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        conn.execute("UPDATE pages SET props = ? WHERE id = 'b-s1'",
                     (json.dumps({"Stop": "x", "Place": ["b-p1"], "Date": {"start": "2026-11-12T10:00:00.000Z"}}),))
        conn.commit()
        assert [p["id"] for p, _ in research.hours_candidates(conn, TODAY, True, B)] == ["b-p1"]
        assert research.hours_candidates(conn, TODAY, True, A) == []
        conn.close()


class TestEditsAreOneTripsToo:
    class Notion:
        def __init__(self):
            self.sent = []

        def __call__(self, request):
            body = json.loads(request.content or b"{}")
            self.sent.append((request.method, request.url.path, body))
            if request.method == "POST" and request.url.path == "/v1/pages":
                return httpx.Response(200, json=row("b-new", "Stop", "New stop"))
            return httpx.Response(200, json=row(request.url.path.rsplit("/", 1)[-1], "Stop", "Edited"))

    def test_a_stop_added_to_one_trip_lands_in_that_trip_and_is_its_own_to_take_back(self, two_trips, monkeypatch):
        monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: None)
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        fake = self.Notion()
        flat = edits.add_stop("b-p1", "2026-11-12", client=client_for(fake), trip_id=B)
        assert flat["id"] == "b-new"
        assert fake.sent[0][2]["parent"]["data_source_id"] == B_ITIN if "data_source_id" in fake.sent[0][2].get("parent", {}) \
            else B_ITIN in json.dumps(fake.sent[0][2]["parent"])
        conn = trip_db.connect()
        assert ids(conn, B, "itinerary") == ["b-new", "b-s1"] and ids(conn, A, "itinerary") == ["a-s1", "a-s2"]
        assert json.loads(conn.execute("SELECT value FROM settings WHERE key = ?", ("created_stops:" + B,)).fetchone()[0]) == ["b-new"]
        assert conn.execute("SELECT 1 FROM settings WHERE key = 'created_stops'").fetchone() is None
        conn.close()
        edits.remove_added_stop("b-new", client=client_for(fake))
        conn = trip_db.connect()
        assert ids(conn, B, "itinerary") == ["b-s1"] and ids(conn, A, "itinerary") == ["a-s1", "a-s2"]
        conn.close()

    def test_a_stop_is_never_related_to_another_trips_place(self, two_trips, monkeypatch):
        monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: None)
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        fake = self.Notion()
        with pytest.raises(edits.EditRefused, match="no such place"):
            edits.add_stop("a-p1", "2026-11-12", client=client_for(fake), trip_id=B)
        with pytest.raises(edits.EditRefused, match="no such place"):
            edits.add_stop("b-p1", "2026-10-30", client=client_for(fake))           # Mexico City, by default
        assert fake.sent == []

    def test_an_edit_to_a_page_follows_the_calendar_of_the_trip_it_is_in(self, two_trips, monkeypatch):
        followed = []
        monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: followed.append(trip_id))
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        assert followed == [A, B]               # each sync follows its own trip's calendar
        followed.clear()
        edits.mark_booked("b-s1", "OK", client=client_for(self.Notion()))
        edits.mark_booked("a-s1", "OK", client=client_for(self.Notion()))
        assert followed == [B, A]
        conn = trip_db.connect()
        assert [r["trip_id"] for r in conn.execute("SELECT trip_id FROM pages WHERE id IN ('b-s1', 'a-s1') ORDER BY id")] == [A, B]
        conn.close()


class TestTheCalendarIsOneTripsToo:
    def test_reconciling_one_trip_removes_only_its_own_events(self, two_trips, monkeypatch):
        removed, made = [], []
        monkeypatch.setattr(calendar_sync, "available", lambda: {"ok": True})
        monkeypatch.setattr(calendar_sync, "DELETE", lambda event_id: removed.append(event_id))
        monkeypatch.setattr(calendar_sync, "INSERT", lambda body: made.append(body["summary"]) or "ev-new-%d" % len(made))
        sync.run(client_for(two_trips))
        sync.run(client_for(two_trips), trip_id=B)
        conn = trip_db.connect()
        calendar_sync._set(conn, "calendar_enabled", "1")
        conn.execute("INSERT INTO calendar_events (key, event_id, digest, trip_id) VALUES ('stop:gone-a', 'ev-a', 'd', ?)", (A,))
        conn.execute("INSERT INTO calendar_events (key, event_id, digest, trip_id) VALUES ('stop:gone-b', 'ev-b', 'd', ?)", (B,))
        conn.commit()
        conn.close()
        result = calendar_sync.reconcile(TODAY, trip_id=B)
        assert result["ok"] is True and removed == ["ev-b"]
        assert len(made) == 1                    # Lisbon's own timed stop, none of Mexico City's
        conn = trip_db.connect()
        assert sorted((r["key"], r["trip_id"]) for r in conn.execute("SELECT key, trip_id FROM calendar_events")) \
            == [("stop:b-s1", B), ("stop:gone-a", A)]
        conn.close()
        calendar_sync.reconcile(TODAY)
        assert removed == ["ev-b", "ev-a"]
        conn = trip_db.connect()
        assert sorted((r["key"], r["trip_id"]) for r in conn.execute("SELECT key, trip_id FROM calendar_events")) \
            == [("stop:a-s1", A), ("stop:a-s2", A), ("stop:b-s1", B)]
        conn.close()
