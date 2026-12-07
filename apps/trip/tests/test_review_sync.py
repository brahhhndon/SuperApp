"""The pre-deploy review's findings on storage, the watcher and the trips list (2026-11-11), each pinned by
a test that failed before its fix (review-trip-sync.md: H1, M1-M5, L1-L6).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from apps.trip import creation, db as trip_db, discovery, plan, sync, trips, when
from apps.trip.notion import NotionError
from apps.trip.tests.fake_notion import TRAVEL_PLANS
from apps.trip.tests.test_trip_create import REQUEST, TODAY, fake, make  # noqa: F401  (the fixtures)
from apps.trip.tests.test_trip_list import B, C, D, MX, add, conn, mexico  # noqa: F401  (the fixtures)


# ── H1 / L2: each trip on its own clock ────────────────────────────────────────────────────────

class TestEachTripOnItsOwnClock:
    def at(self, monkeypatch, instant):
        monkeypatch.setattr(when, "now", lambda trip_id=None: instant.astimezone(when.zone(trip_id)))

    def test_the_list_judges_a_trip_by_its_own_date_when_no_date_is_given(self, conn, monkeypatch):
        mexico(conn)
        add(conn, B, "Tokyo", "2026-11-13", "2026-11-16", timezone="Asia/Tokyo")
        # 16:00 UTC on Nov 12 is already Nov 13 in Tokyo, and still Nov 12 in New York and Mexico City.
        self.at(monkeypatch, datetime(2026, 11, 12, 16, 0, tzinfo=timezone.utc))
        listed = trips.listing(None, conn)
        assert listed["current"] == B
        assert next(t for t in listed["trips"] if t["id"] == B)["state"] == "now"

    def test_a_trip_still_on_in_its_zone_is_current_after_the_servers_date_has_passed_its_end(self, conn, monkeypatch):
        add(conn, B, "Honolulu", "2026-11-09", "2026-11-12", timezone="Pacific/Honolulu")
        # 05:00 UTC on Nov 13 is 19:00 on Nov 12 in Honolulu: its last day. The server's date is already the 13th.
        self.at(monkeypatch, datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc))
        assert trips.listing(None, conn)["current"] == B

    def test_a_given_date_still_wins(self, conn):
        mexico(conn)
        add(conn, B, "Tokyo", "2026-11-13", "2026-11-16", timezone="Asia/Tokyo")
        listed = trips.listing(date(2026, 11, 12), conn)
        assert next(t for t in listed["trips"] if t["id"] == B)["state"] == "soon"        # on that date, whatever the clocks say


# ── M3: a look that is already running ─────────────────────────────────────────────────────────

class TestARunningLook:
    def test_the_job_says_it_is_already_looking_instead_of_failing(self):
        assert discovery._lock.acquire(blocking=False)
        try:
            assert discovery.run_watch_job() == "already looking"
        finally:
            discovery._lock.release()


# ── M4: a database the owner deleted ───────────────────────────────────────────────────────────

class TestADeletedDatabase:
    def test_a_trip_whose_places_database_is_gone_goes_back_to_an_idea_and_stops_syncing(self, fake):
        create_conn = trip_db.connect()
        out, _ = make(fake)
        row = create_conn.execute("SELECT * FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert row["kind"] == "planned" and row["places_ds"]
        places = next(d for d in fake.databases.values() if d["parent"].get("page_id") == out["id"]
                      and fake._plain_title(d["title"]) == "Places")
        places["in_trash"] = True                                       # the owner deletes it in Notion
        fake.pages[out["id"]]["last_edited_time"] = "2026-11-12T09:00:00.000Z"
        discovery.watch(fake, TODAY)
        after = create_conn.execute("SELECT * FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert after["places_ds"] is None and after["kind"] == "idea"
        assert out["id"] not in trips.window(TODAY, create_conn)

    def test_mexico_citys_databases_are_never_cleared_by_a_look_that_cannot_find_them(self, conn):
        conn.execute("UPDATE trips SET itinerary_ds = 'i', places_ds = 'p' WHERE id = ?", (MX,))
        conn.commit()
        row = {"id": MX, "edited": "x", "url": "u", "props": {}}
        discovery._upsert(conn, row, "Mexico City", {"start": "2026-10-23", "end": "2026-11-02"},
                          {"itinerary": "", "places": "", "modules": []})
        kept = conn.execute("SELECT itinerary_ds, places_ds FROM trips WHERE id = ?", (MX,)).fetchone()
        assert (kept["itinerary_ds"], kept["places_ds"]) == ("i", "p")

    def test_a_trip_whose_syncs_keep_failing_is_not_tried_every_thirty_minutes(self, conn, monkeypatch):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        now = datetime.now(timezone.utc)
        for minutes in (100, 70, 40):
            conn.execute("INSERT INTO syncs (trip_id, started_at, ok, error) VALUES (?, ?, 0, 'gone')",
                         (B, (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.commit()
        tried = []
        monkeypatch.setattr(sync, "run", lambda client, trip_id=None: tried.append(trip_id))
        discovery._sync_window(conn, object(), date(2026, 11, 11), [])
        assert tried == []

    def test_one_good_sync_among_them_and_it_is_tried_again(self, conn, monkeypatch):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        now = datetime.now(timezone.utc)
        for minutes, ok in ((100, 0), (70, 1), (40, 0)):
            conn.execute("INSERT INTO syncs (trip_id, started_at, ok) VALUES (?, ?, ?)",
                         (B, (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"), ok))
        conn.commit()
        tried = []
        monkeypatch.setattr(sync, "run", lambda client, trip_id=None: tried.append(trip_id))
        discovery._sync_window(conn, object(), date(2026, 11, 11), [])
        assert tried == [B]


# ── L3 / L6: what a sync records ───────────────────────────────────────────────────────────────

class TestWhatASyncRecords:
    def test_a_sync_stamps_when_the_trip_was_last_read(self, fake):
        create_conn = trip_db.connect()
        out, _ = make(fake)
        create_conn.execute("UPDATE trips SET last_synced_at = NULL WHERE id = ?", (out["id"],))
        create_conn.commit()
        sync.run(fake, trip_id=out["id"])
        assert create_conn.execute("SELECT last_synced_at FROM trips WHERE id = ?", (out["id"],)).fetchone()[0]

    def test_a_sync_that_fails_for_any_reason_is_finished_not_left_open(self, fake, monkeypatch):
        create_conn = trip_db.connect()
        out, _ = make(fake)
        monkeypatch.setattr(fake, "query", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
        with pytest.raises(ValueError):
            sync.run(fake, trip_id=out["id"])
        row = create_conn.execute("SELECT ok, finished_at, error FROM syncs WHERE trip_id = ? ORDER BY id DESC LIMIT 1",
                                  (out["id"],)).fetchone()
        assert row["ok"] == 0 and row["finished_at"] and "boom" in row["error"]


# ── L1: reading the list does not rebuild a plan every time, and a dateless row does not wipe dates ─

class TestReadingTheList:
    def test_a_planned_trip_with_no_dates_in_its_plan_is_not_rebuilt_on_every_listing(self, conn, monkeypatch):
        add(conn, B, "Lisbon", None, None)
        built = []
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: built.append(trip_id) or {"trip": {}})
        trips.listing(TODAY, conn)
        trips.listing(TODAY, conn)
        trips.listing(TODAY, conn)
        assert built.count(B) == 1

    def test_dates_found_in_the_plan_are_kept_once(self, conn, monkeypatch):
        add(conn, B, "Lisbon", None, None)
        monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: {"trip": {"start": "2026-11-09", "end": "2026-11-14"}})
        trips.listing(TODAY, conn)
        row = conn.execute("SELECT start_date, end_date FROM trips WHERE id = ?", (B,)).fetchone()
        assert (row["start_date"], row["end_date"]) == ("2026-11-09", "2026-11-14")

    def test_a_look_at_a_row_with_no_date_does_not_erase_the_dates_the_trip_has(self, conn):
        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        row = {"id": B, "edited": "x", "url": "u", "props": {}}
        discovery._upsert(conn, row, "Lisbon", {"start": None, "end": None}, None)
        kept = conn.execute("SELECT start_date, end_date FROM trips WHERE id = ?", (B,)).fetchone()
        assert (kept["start_date"], kept["end_date"]) == ("2026-11-09", "2026-11-14")


# ── L4: the calendar's last answer is each trip's own ──────────────────────────────────────────

class TestTheCalendarsLastAnswer:
    def test_one_trips_success_does_not_hide_another_trips_refusal(self, conn):
        from apps.trip import calendar_sync

        add(conn, B, "Lisbon", "2026-11-09", "2026-11-14")
        calendar_sync._record(conn, trip=B, ok=False, message="Google Calendar refused a change: 403")
        calendar_sync._record(conn, trip=MX, ok=True, message="already up to date")
        shown = calendar_sync.status()
        assert shown["last"]["ok"] is False and "refused" in shown["last"]["message"]
        assert shown["trips"][B]["ok"] is False and shown["trips"][MX]["ok"] is True

    def test_all_well_shows_the_latest(self, conn):
        from apps.trip import calendar_sync

        calendar_sync._record(conn, trip=MX, ok=True, message="first")
        calendar_sync._record(conn, trip=B, ok=True, message="second")
        assert calendar_sync.status()["last"]["message"] == "second"
