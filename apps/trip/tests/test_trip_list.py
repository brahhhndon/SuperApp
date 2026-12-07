"""The trips list (2026-11-11): trips are Notion's Travel Plans rows, found by a watch and kept
in `trips`; the current one is pinned, in progress, next, or none; Mexico City leaves the main
view by ending, and stays in the history.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import db as trip_db
from apps.trip import discovery, notion, routes, scope, sync, trips

MX = scope.DEFAULT_TRIP_ID
TODAY = date(2026, 11, 11)
B = "bbbbbbbb-0000-0000-0000-000000000001"      # a trip with a plan
C = "cccccccc-0000-0000-0000-000000000002"      # an idea: dates only
D = "dddddddd-0000-0000-0000-000000000003"      # another trip with a plan
SOURCE = "d0654fad-8280-4210-901c-bd423643ea83"
B_ITIN, B_PLACES = "b1b1b1b1-0000-0000-0000-000000000001", "b2b2b2b2-0000-0000-0000-000000000002"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.delenv("TRIP_NOTION_TRIPS", raising=False)
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)
    connection = trip_db.connect()
    yield connection
    connection.close()


def add(conn, trip_id, name, start, end, plan=True, **more):
    cols = {"id": trip_id, "name": name, "start_date": start, "end_date": end,
            "itinerary_ds": B_ITIN if plan else None, "places_ds": B_PLACES if plan else None,
            "kind": "planned" if plan else "idea", **more}
    conn.execute("INSERT INTO trips ({}) VALUES ({})".format(",".join(cols), ",".join("?" * len(cols))), list(cols.values()))
    conn.commit()


def mexico(conn, start="2026-10-23", end="2026-11-02", synced=True):
    conn.execute("UPDATE trips SET start_date = ?, end_date = ? WHERE id = ?", (start, end, MX))
    if synced:
        conn.execute("INSERT INTO syncs (trip_id, ok, finished_at) VALUES (?, 1, '2026-10-30T00:00:00Z')", (MX,))
    conn.commit()


def current(conn, today=TODAY):
    return trips.listing(today, conn)["current"]


class TestWhichTripIsCurrent:
    def test_a_trip_that_has_ended_is_not_current_so_mexico_city_leaves_the_main_view(self, conn):
        mexico(conn)
        out = trips.listing(TODAY, conn)
        assert out["current"] is None
        assert [(t["id"], t["state"]) for t in out["trips"]] == [(MX, "past")]

    def test_while_it_runs_it_is_current(self, conn):
        mexico(conn)
        assert current(conn, date(2026, 10, 28)) == MX

    def test_a_trip_in_progress_beats_the_next_one(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10")
        assert current(conn) == B

    def test_with_none_in_progress_the_next_to_start_is_current(self, conn):
        mexico(conn)
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10")
        add(conn, B, "Lisbon", "2026-12-20", "2026-12-27")
        assert current(conn) == B

    def test_two_in_progress_the_one_that_began_last(self, conn):
        mexico(conn, "2026-11-08", "2026-11-14")
        add(conn, B, "Lisbon", "2026-11-10", "2026-11-12")
        assert current(conn) == B

    def test_an_idea_with_no_plan_is_listed_but_never_current(self, conn):
        mexico(conn)
        add(conn, C, "Kauai", "2026-11-10", "2026-11-20", plan=False)
        out = trips.listing(TODAY, conn)
        assert out["current"] is None
        idea = next(t for t in out["trips"] if t["id"] == C)
        assert (idea["kind"], idea["has_plan"], idea["state"]) == ("idea", False, "now")

    def test_a_pinned_trip_is_current_even_when_over(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        trips.pin(MX, TODAY)
        out = trips.listing(TODAY, conn)
        assert (out["current"], out["pinned"]) == (MX, True)
        assert trips.pin(None, TODAY)["current"] == B                  # let go: by date again

    def test_a_trip_notion_no_longer_has_stays_in_the_history_and_cannot_be_current_or_pinned(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14", gone_at="2026-11-10T00:00:00Z")
        out = trips.listing(TODAY, conn)
        assert out["current"] is None and next(t for t in out["trips"] if t["id"] == B)["gone"] is True
        with pytest.raises(trips.Refused, match="no longer in Notion"):
            trips.pin(B, TODAY)

    def test_a_pin_on_a_trip_that_went_is_ignored(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10", pinned_at="2026-11-01T00:00:00Z", gone_at="2026-11-10T00:00:00Z")
        assert current(conn) == B

    def test_pinning_an_idea_or_an_unknown_trip_is_refused(self, conn):
        add(conn, C, "Kauai", "2027-01-01", "2027-01-05", plan=False)
        with pytest.raises(trips.Refused, match="no plan"):
            trips.pin(C, TODAY)
        with pytest.raises(LookupError):
            trips.pin("nope", TODAY)

    def test_only_one_trip_is_pinned(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-12-01", "2026-12-05")
        trips.pin(MX, TODAY)
        trips.pin(B, TODAY)
        assert [r[0] for r in conn.execute("SELECT id FROM trips WHERE pinned_at IS NOT NULL")] == [B]

    def test_the_list_is_newest_first_and_a_hidden_trip_is_not_in_it(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-12-20", "2026-12-27")
        add(conn, D, "Kyoto", "2027-03-01", "2027-03-10", hidden_at="2026-11-01T00:00:00Z")
        assert [t["id"] for t in trips.listing(TODAY, conn)["trips"]] == [B, MX]

    def test_mexico_city_seeded_without_dates_takes_them_from_its_sync_once(self, conn, monkeypatch):
        conn.execute("INSERT INTO syncs (trip_id, ok, finished_at) VALUES (?, 1, '2026-10-30T00:00:00Z')", (MX,))
        conn.commit()
        asked = []
        from apps.trip import plan as trip_plan

        def build(today, c, trip_id=None):
            asked.append(trip_id)
            return {"trip": {"start": "2026-10-23", "end": "2026-11-02"}}
        monkeypatch.setattr(trip_plan, "build", build)
        assert trips.listing(TODAY, conn)["trips"][0]["state"] == "past"
        assert trips.listing(TODAY, conn)["trips"][0]["end"] == "2026-11-02"
        assert asked == [MX]                                           # read once, then kept in the row
        assert conn.execute("SELECT end_date FROM trips WHERE id = ?", (MX,)).fetchone()[0] == "2026-11-02"


class TestTheTripsKeptInStepWithNotion:
    def test_the_current_one_a_pinned_one_one_in_progress_and_one_starting_within_90_days(self, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")                          # in progress
        add(conn, D, "Kyoto", (TODAY + timedelta(days=89)).isoformat(), (TODAY + timedelta(days=95)).isoformat())
        far = "eeeeeeee-0000-0000-0000-000000000005"
        add(conn, far, "Cusco", (TODAY + timedelta(days=200)).isoformat(), (TODAY + timedelta(days=205)).isoformat())
        assert sorted(trips.window(TODAY, conn)) == sorted([B, D])

    def test_a_trip_that_has_ended_is_history_and_is_not_read_again(self, conn):
        mexico(conn)
        assert trips.window(TODAY, conn) == []

    def test_a_pinned_past_trip_is_kept_in_step(self, conn):
        mexico(conn)
        trips.pin(MX, TODAY)
        assert trips.window(TODAY, conn) == [MX]

    def test_an_idea_and_a_gone_trip_are_not_read(self, conn):
        add(conn, C, "Kauai", "2026-11-12", "2026-11-14", plan=False)
        add(conn, B, "Lisbon", "2026-11-12", "2026-11-14", gone_at="2026-11-10T00:00:00Z")
        assert trips.window(TODAY, conn) == []


# ── A fake Travel Plans ───────────────────────────────────────────────────────

def rt(text):
    return [{"type": "text", "text": {"content": text}, "plain_text": text, "href": None}]


def tp_row(pid, name, start, end, edited="2026-11-01T00:00:00.000Z"):
    return {"object": "page", "id": pid, "url": "https://www.notion.so/" + pid.replace("-", ""), "in_trash": False,
            "last_edited_time": edited, "properties": {
                "Name": {"id": "title", "type": "title", "title": rt(name)},
                "Date": {"id": "d", "type": "date", "date": {"start": start, "end": end, "time_zone": None} if start else None}}}


class FakeNotion:
    """Travel Plans and the pages of its rows. `children` maps a page id to its child database
    titles; `ids` are the databases' data sources."""

    def __init__(self, rows, children=None, parent=None, broken=()):
        self.rows, self.children, self.broken = list(rows), children or {}, set(broken)
        self.parent = parent or {"type": "data_source_id", "data_source_id": SOURCE, "database_id": "dbdbdbdb-0000-0000-0000-000000000000"}
        self.calls = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if self.down:
            return httpx.Response(401, json={"code": "unauthorized", "message": "no"})
        if path == "/v1/pages/" + MX:
            return httpx.Response(200, json={"object": "page", "id": MX, "parent": self.parent, "properties": {}})
        if path.startswith("/v1/databases/"):
            dbid = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"object": "database", "id": dbid,
                                             "data_sources": [{"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "ds" + dbid)), "name": "x"}]})
        if path == "/v1/data_sources/{}/query".format(SOURCE):
            return httpx.Response(200, json={"object": "list", "results": self.rows, "has_more": False, "next_cursor": None})
        if path.startswith("/v1/blocks/") and path.endswith("/children"):
            page = path.split("/")[3]
            if page in self.broken:
                return httpx.Response(404, json={"code": "object_not_found", "message": page})
            blocks = [{"object": "block", "id": str(uuid.uuid5(uuid.NAMESPACE_URL, page + t)), "type": "child_database",
                       "child_database": {"title": t}} for t in self.children.get(page, [])]
            return httpx.Response(200, json={"object": "list", "results": blocks, "has_more": False, "next_cursor": None})
        return httpx.Response(404, json={"code": "object_not_found", "message": path})

    def reads(self, kind):
        return [c for c in self.calls if kind in c[1]]


def client_for(fake):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def synced(monkeypatch):
    """The per-trip sync replaced by a recorder: what is read is what the window says."""
    asked = []

    def run(client=None, trip_id=None):
        asked.append(trip_id)
        return {}
    monkeypatch.setattr(sync, "run", run)
    return asked


def row_of(conn, trip_id):
    return conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()


GUIDE = ["Itinerary", "Places", "Trip days"]


class TestFindingTrips:
    def rows(self):
        return [tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02"),
                tp_row(B, "Lisbon", "2026-11-09", "2026-11-14"),
                tp_row(C, "Kauai", None, None)]

    def test_it_finds_travel_plans_from_mexico_citys_page_and_keeps_it(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE})
        out = discovery.watch(client_for(fake), TODAY)
        assert out["ok"] and out["rows"] == 3
        assert len(fake.reads("/v1/pages/")) == 1
        discovery.watch(client_for(fake), TODAY)
        assert len(fake.reads("/v1/pages/")) == 1                      # kept: no request to find it again
        assert conn.execute("SELECT value FROM settings WHERE key = 'trips_source'").fetchone()[0] == SOURCE

    def test_a_page_in_a_database_that_names_only_the_database_still_finds_the_data_source(self, conn, synced):
        fake = FakeNotion(self.rows(), parent={"type": "database_id", "database_id": "abcdabcd-0000-0000-0000-000000000000"})
        fake.rows = self.rows()
        original = fake.__call__

        def call(request):
            if request.url.path == "/v1/databases/abcdabcd-0000-0000-0000-000000000000":
                return httpx.Response(200, json={"object": "database", "data_sources": [{"id": SOURCE}]})
            return original(request)
        assert discovery.watch(client_for(call), TODAY)["ok"]

    def test_an_id_in_env_wins(self, conn, synced, monkeypatch):
        monkeypatch.setenv("TRIP_NOTION_TRIPS", "collection://" + SOURCE)
        fake = FakeNotion(self.rows())
        assert discovery.watch(client_for(fake), TODAY)["ok"]
        assert fake.reads("/v1/pages/") == []

    def test_a_row_with_both_databases_is_a_plan_and_one_without_is_an_idea(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, C: []})
        out = discovery.watch(client_for(fake), TODAY)
        assert (out["rows"], out["new"]) == (3, 2)                      # Mexico City was seeded
        plan, idea = row_of(conn, B), row_of(conn, C)
        assert (plan["kind"], plan["name"], plan["start_date"], plan["end_date"]) == ("planned", "Lisbon", "2026-11-09", "2026-11-14")
        assert plan["itinerary_ds"] and plan["places_ds"] and plan["itinerary_ds"] != plan["places_ds"]
        assert json.loads(plan["modules"]) == GUIDE
        assert (idea["kind"], idea["start_date"], idea["itinerary_ds"]) == ("idea", None, None)

    def test_a_date_with_a_time_is_the_day_and_one_day_is_a_range_of_one(self, conn, synced):
        fake = FakeNotion([tp_row(B, "Lisbon", "2026-11-09T09:00:00.000+00:00", None)], children={B: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        assert (row_of(conn, B)["start_date"], row_of(conn, B)["end_date"]) == ("2026-11-09", "2026-11-09")

    def test_mexico_city_is_still_a_plan_and_gets_its_dates(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        mx = row_of(conn, MX)
        assert (mx["kind"], mx["start_date"], mx["end_date"]) == ("planned", "2026-10-23", "2026-11-02")

    def test_a_quiet_look_reads_no_page_for_a_trip_it_knows(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, C: []})
        discovery.watch(client_for(fake), TODAY)
        first = len(fake.reads("/children"))
        discovery.watch(client_for(fake), TODAY)
        # Only the idea (no databases yet) is looked at again: a trip with its databases and an unchanged row is not.
        assert len(fake.reads("/children")) - first == 1

    def test_a_row_edited_since_is_looked_at_again(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, C: []})
        discovery.watch(client_for(fake), TODAY)
        fake.rows[1] = tp_row(B, "Lisbon and Porto", "2026-11-09", "2026-11-16", edited="2026-11-05T00:00:00.000Z")
        out = discovery.watch(client_for(fake), TODAY)
        assert out["changed"] == 1 and row_of(conn, B)["name"] == "Lisbon and Porto" and row_of(conn, B)["end_date"] == "2026-11-16"

    def test_a_databases_added_to_an_idea_make_it_a_plan(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, C: []})
        discovery.watch(client_for(fake), TODAY)
        fake.children[C] = GUIDE
        discovery.watch(client_for(fake), TODAY)
        assert row_of(conn, C)["kind"] == "planned"


class TestATripThatGoes:
    def test_it_is_marked_gone_not_deleted_and_comes_back(self, conn, synced):
        rows = [tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02"), tp_row(B, "Lisbon", "2026-11-09", "2026-11-14")]
        fake = FakeNotion(rows, children={MX: GUIDE, B: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        fake.rows = rows[:1]
        out = discovery.watch(client_for(fake), TODAY)
        assert out["gone"] == 1 and row_of(conn, B)["gone_at"] and row_of(conn, B)["name"] == "Lisbon"
        assert B in [t["id"] for t in trips.listing(TODAY, conn)["trips"]]
        fake.rows = rows
        discovery.watch(client_for(fake), TODAY)
        assert row_of(conn, B)["gone_at"] is None

    def test_an_empty_answer_is_not_believed(self, conn, synced):
        fake = FakeNotion([tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02")], children={MX: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        fake.rows = []
        out = discovery.watch(client_for(fake), TODAY)
        assert out["gone"] == 0 and row_of(conn, MX)["gone_at"] is None


class TestFailures:
    def test_one_trips_failure_does_not_stop_the_others(self, conn, synced):
        rows = [tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02"), tp_row(B, "Lisbon", "2026-11-09", "2026-11-14"),
                tp_row(D, "Kyoto", "2027-03-01", "2027-03-10")]
        fake = FakeNotion(rows, children={MX: GUIDE, D: GUIDE}, broken={B})
        out = discovery.watch(client_for(fake), TODAY)
        assert out["ok"] and len(out["failed"]) == 1 and B in out["failed"][0]
        assert row_of(conn, D)["kind"] == "planned" and row_of(conn, B) is None

    def test_notion_unreadable_is_not_ok_and_leaves_everything_as_it_was(self, conn, synced):
        fake = FakeNotion([tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02")])
        fake.down = True
        before = [tuple(r) for r in conn.execute("SELECT * FROM trips")]
        out = discovery.watch(client_for(fake), TODAY)
        assert out["ok"] is False and "NOTION_TOKEN" in out["error"]
        assert [tuple(r) for r in conn.execute("SELECT * FROM trips")] == before

    def test_the_scheduled_job_is_red_when_notion_cannot_be_read_or_a_trip_failed(self, conn, monkeypatch):
        monkeypatch.setattr(discovery, "watch", lambda *a, **k: {"ok": False, "error": "no"})
        with pytest.raises(RuntimeError, match="could not read Travel Plans"):
            discovery.run_watch_job()
        monkeypatch.setattr(discovery, "watch", lambda *a, **k: {"ok": True, "failed": ["x: boom"], "rows": 1})
        with pytest.raises(RuntimeError, match="1 trip"):
            discovery.run_watch_job()
        monkeypatch.setattr(discovery, "watch", lambda *a, **k: {"ok": True, "failed": [], "rows": 2, "new": 1, "changed": 0, "gone": 0, "synced": 1})
        assert "2 trip(s), 1 new" in discovery.run_watch_job()

    def test_a_look_while_one_is_running_waits_for_it(self, conn, synced):
        assert discovery._lock.acquire(blocking=False)
        try:
            assert discovery.watch(client_for(FakeNotion([])), TODAY) == {"ok": True, "skipped": "already looking"}
        finally:
            discovery._lock.release()


class TestWhatIsSynced:
    def rows(self, edited="2026-11-01T00:00:00.000Z"):
        return [tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02"),
                tp_row(B, "Lisbon", "2026-11-09", "2026-11-14", edited),
                tp_row(D, "Kyoto", (TODAY + timedelta(days=200)).isoformat(), (TODAY + timedelta(days=205)).isoformat())]

    def test_only_a_trip_in_the_window_is_read_and_a_past_one_is_not(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, D: GUIDE})
        out = discovery.watch(client_for(fake), TODAY)
        assert synced == [B] and out["synced"] == 1

    def test_a_trip_is_not_read_again_within_the_hours_unless_it_changed(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, D: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        discovery.watch(client_for(fake), TODAY)
        assert synced == [B]
        fake.rows = self.rows(edited="2999-01-01T00:00:00.000Z")
        discovery.watch(client_for(fake), TODAY)
        assert synced == [B, B]

    def test_an_old_read_is_repeated(self, conn, synced):
        fake = FakeNotion(self.rows(), children={MX: GUIDE, B: GUIDE, D: GUIDE})
        discovery.watch(client_for(fake), TODAY)
        conn.execute("UPDATE trips SET last_synced_at = '2020-01-01T00:00:00Z' WHERE id = ?", (B,))
        conn.commit()
        discovery.watch(client_for(fake), TODAY)
        assert synced == [B, B]

    def test_a_failed_sync_is_counted_and_does_not_stop_the_next(self, conn, monkeypatch):
        asked = []

        def run(client=None, trip_id=None):
            asked.append(trip_id)
            if trip_id == B:
                raise notion.NotionError("no access")
        monkeypatch.setattr(sync, "run", run)
        near = tp_row(D, "Kyoto", "2026-12-01", "2026-12-05")
        fake = FakeNotion([tp_row(MX, "Mexico City", "2026-10-23", "2026-11-02"),
                           tp_row(B, "Lisbon", "2026-11-09", "2026-11-14"), near], children={MX: GUIDE, B: GUIDE, D: GUIDE})
        out = discovery.watch(client_for(fake), TODAY)
        assert sorted(asked) == sorted([B, D]) and out["synced"] == 1 and "no access" in out["failed"][0]
        assert row_of(conn, B)["last_synced_at"] is None and row_of(conn, D)["last_synced_at"]


# ── The routes ────────────────────────────────────────────────────────────────

@pytest.fixture
def api(conn):
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/trip")
    return TestClient(app)


class TestRoutes:
    def test_the_list_says_which_is_current(self, api, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        out = api.get("/api/trip/trips", params={"today": "2026-11-11"}).json()
        assert out["current"] == B and [t["id"] for t in out["trips"]] == [B, MX]

    def test_pin_and_let_go(self, api, conn):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        pinned = api.post("/api/trip/trips/{}/pin".format(MX), params={"today": "2026-11-11"}).json()
        assert (pinned["current"], pinned["pinned"]) == (MX, True)
        back = api.delete("/api/trip/trips/pin", params={"today": "2026-11-11"}).json()
        assert (back["current"], back["pinned"]) == (B, False)

    def test_pinning_what_cannot_be_pinned_is_a_clear_refusal_not_an_error(self, api, conn):
        add(conn, C, "Kauai", "2027-01-01", "2027-01-05", plan=False)
        assert api.post("/api/trip/trips/{}/pin".format(C)).status_code == 400
        assert api.post("/api/trip/trips/nope/pin").status_code == 404

    def test_a_trip_the_section_does_not_have_is_a_404_on_any_route(self, api, conn):
        assert api.get("/api/trip/status", params={"trip": "nope"}).status_code == 404

    def test_a_route_is_for_the_trip_named_and_only_for_that_request(self, api, conn):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        conn.execute("INSERT INTO syncs (trip_id, ok, finished_at, trip_name) VALUES (?, 1, '2026-11-10T00:00:00Z', 'Lisbon')", (B,))
        conn.commit()
        assert api.get("/api/trip/status", params={"trip": B}).json()["last_success"]["trip_name"] == "Lisbon"
        assert api.get("/api/trip/status").json()["last_success"] is None          # Mexico City's, as before
        assert scope.resolve(None) == MX                                           # nothing leaked out of the request

    def test_the_plan_with_no_current_trip_says_so_and_is_not_an_error(self, api, conn):
        mexico(conn)
        r = api.get("/api/trip/plan", params={"today": "2026-11-11"})
        assert r.status_code == 200 and r.json()["no_trip"] is True and r.json()["synced"] is False

    def test_the_plan_with_no_trip_named_is_the_current_trips(self, api, conn, monkeypatch):
        mexico(conn)
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        from apps.trip import plan as trip_plan
        asked = []
        monkeypatch.setattr(trip_plan, "build", lambda on, conn=None, trip_id=None: asked.append(trip_id) or {"synced": True, "trip": {}})
        api.get("/api/trip/plan", params={"today": "2026-11-11"})
        api.get("/api/trip/plan", params={"today": "2026-11-11", "trip": MX})
        assert asked == [B, MX]

    def test_refresh_looks_at_travel_plans_and_a_failure_is_a_502(self, api, conn, monkeypatch):
        monkeypatch.setattr(discovery, "watch", lambda *a, **k: {"ok": True, "rows": 1, "failed": []})
        assert api.post("/api/trip/trips/refresh").json()["rows"] == 1
        monkeypatch.setattr(discovery, "watch", lambda *a, **k: {"ok": False, "error": "Notion refused the token"})
        r = api.post("/api/trip/trips/refresh")
        assert r.status_code == 502 and "token" in r.json()["detail"]


class TestTheRequestsTrip:
    def test_an_explicit_trip_beats_the_requests_and_a_job_has_none(self):
        assert scope.resolve("x") == "x" and scope.resolve(None) == MX
        with scope.use("b"):
            assert scope.resolve(None) == "b" and scope.resolve("x") == "x"
        assert scope.resolve(None) == MX

    def test_migration_011_adds_the_pin_and_the_gone_marker(self, conn):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trips)")}
        assert {"pinned_at", "gone_at", "seen_at", "watched_at"} <= cols
