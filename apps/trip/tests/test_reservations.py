"""Notion's Oct 18 additions: the guide's own databases, found beside the
Itinerary, and the reservation fields — status, deadlines, the details a
booking card shows.

Values are the trip's own, read from Notion that day: Sartoria's Cancel by is
`2026-11-01T02:30:00.000Z` (8:30pm on Oct 31 in Mexico City), Em's Reconfirm
by `2026-10-27T03:30:00.000Z`, and Madre Café's Cancel by a bare date.
"""

import json
import shutil
import sqlite3
from datetime import date

import httpx
import pytest

from apps.trip import booking, calendar_sync, db as trip_db, notion, plan, reminders, sync
from apps.trip.tests.test_notion_sync import (
    ITIN, PLACES, TRIP_PAGE, FakeNotion, client_for, configured, page, rt, schema)  # noqa: F401

TODAY = date(2026, 10, 18)
DAYS_ID = "8e4f0d44-0123-4567-89ab-cdef01234567"
OTHER_TRIPS_DAYS = "8e4f0d44-0123-4567-89ab-000000000000"
CRAWLS_ID = "9e5f0e55-0123-4567-89ab-cdef01234567"


class GuideNotion(FakeNotion):
    """The fake Notion, with the guide's databases beside the Itinerary — and
    another trip's "Trip days" that must not be read."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.searches = []

    def __call__(self, request):
        path = request.url.path
        if path in ("/v1/search",) or DAYS_ID in path or OTHER_TRIPS_DAYS in path or CRAWLS_ID in path:
            self.calls.append((request.method, path, request.headers.get("Notion-Version")))
        if path.startswith("/v1/data_sources/") and not any(k in path for k in (ITIN, PLACES, DAYS_ID, OTHER_TRIPS_DAYS, CRAWLS_ID)):
            return httpx.Response(404, json={"object": "error", "code": "object_not_found", "message": "gone"})
        if path == "/v1/search":
            q = json.loads(request.content)["query"]
            self.searches.append(q)
            assert json.loads(request.content)["filter"] == {"property": "object", "value": "data_source"}
            hits = {"Trip days": [OTHER_TRIPS_DAYS, DAYS_ID], "Crawls": [CRAWLS_ID]}.get(q, [])
            # Partial objects, as search may return them: no title, no parent.
            return httpx.Response(200, json={"object": "list", "results": [
                {"object": "data_source", "id": h, "properties": {}} for h in hits], "has_more": False})
        if path == "/v1/data_sources/" + DAYS_ID:
            return httpx.Response(200, json={**schema(["Headline"], TRIP_PAGE), "title": rt("Trip days")})
        if path == "/v1/data_sources/" + OTHER_TRIPS_DAYS:
            return httpx.Response(200, json={**schema(["Headline"], "99999999-0000-0000-0000-000000000000"),
                                             "title": rt("Trip days")})
        if path == "/v1/data_sources/" + CRAWLS_ID:
            return httpx.Response(200, json={**schema(["Name"], TRIP_PAGE), "title": rt("Crawls")})
        if path == "/v1/data_sources/{}/query".format(DAYS_ID):
            return httpx.Response(200, json={"object": "list", "has_more": False, "next_cursor": None, "results": [
                page("dddddddd-0000-0000-0000-000000000001", {
                    "Day": {"id": "title", "type": "title", "title": rt("Sat Oct 24")},
                    "Date": {"id": "d", "type": "date", "date": {"start": "2026-10-24", "end": None, "time_zone": None}},
                    "Headline": {"id": "h", "type": "rich_text", "rich_text": rt("San Ángel + dinner at Lina")},
                    "Warning": {"id": "w", "type": "rich_text", "rich_text": rt("Early night.")},
                    "Día de Muertos day": {"id": "m", "type": "checkbox", "checkbox": False},
                })]})
        if path == "/v1/data_sources/{}/query".format(CRAWLS_ID):
            return httpx.Response(500, json={"code": "internal_server_error", "message": "boom"})
        return super().__call__(request)


class TestFindingTheGuide:
    def test_found_beside_the_itinerary_and_read_with_it(self, configured):
        fake = GuideNotion()
        result = sync.run(client_for(fake))
        guide = result["last_success"]["guide"]
        assert guide["days"] == {"rows": 1}
        assert "Día de Muertos events" in guide["muertos"]["error"]
        # A database that cannot be read costs itself, not the sync.
        assert "error" in guide["crawls"]
        assert result["last_success"]["ok"] is True
        payload = plan.build(TODAY)
        saturday = next(d for d in payload["days"] if d["date"] == "2026-10-24")
        assert (saturday["title"], saturday["warnings"]) == ("San Ángel + dinner at Lina", ["Early night."])

    def test_another_trips_database_of_the_same_name_is_not_read(self, configured):
        fake = GuideNotion()
        sync.run(client_for(fake))
        queried = [p for m, p, _ in fake.calls if p.endswith("/query")]
        assert "/v1/data_sources/{}/query".format(DAYS_ID) in queried
        assert not any(OTHER_TRIPS_DAYS in p for p in queried)

    def test_an_id_in_env_wins_and_no_search_is_made_for_it(self, configured, monkeypatch):
        monkeypatch.setenv("TRIP_NOTION_DAYS", DAYS_ID)
        fake = GuideNotion()
        sync.run(client_for(fake))
        assert "Trip days" not in fake.searches

    def test_a_failed_guide_source_keeps_its_last_good_rows(self, configured):
        sync.run(client_for(GuideNotion()))

        class Worse(GuideNotion):
            def __call__(self, request):
                if request.url.path == "/v1/data_sources/{}/query".format(DAYS_ID):
                    return httpx.Response(500, json={"code": "internal_server_error"})
                return super().__call__(request)

        sync.run(client_for(Worse()))
        saturday = next(d for d in plan.build(TODAY)["days"] if d["date"] == "2026-10-24")
        assert saturday["title"] == "San Ángel + dinner at Lina"


class TestARefreshIsNotASearch:
    def test_the_second_sync_remembers_where_the_guide_is(self, configured):
        fake = GuideNotion()
        sync.run(client_for(fake))
        first = list(fake.searches)
        fake.searches.clear()
        sync.run(client_for(fake))
        assert "Trip days" in first
        # What was found and read is remembered; what was not is looked for
        # again — Crawls was found but would not read.
        assert "Trip days" not in fake.searches
        assert "Crawls" in fake.searches

    def test_a_remembered_database_that_vanished_is_looked_for_again(self, configured):
        sync.run(client_for(GuideNotion()))
        conn = trip_db.connect()
        conn.execute("UPDATE settings SET value = ? WHERE key = 'guide_sources'",
                     (json.dumps({"days": "deadbeef-0000-0000-0000-000000000000"}),))
        conn.commit()
        conn.close()
        fake = GuideNotion()
        result = sync.run(client_for(fake))
        assert result["last_success"]["guide"]["days"] == {"rows": 1}
        assert "Trip days" in fake.searches


def test_the_migration_keeps_every_row_it_rebuilds(tmp_path, monkeypatch):
    """004 rebuilds `pages` to widen its CHECK — against a database that has
    rows, built by applying 001–003 and writing to it first."""
    from core import migrate

    old = tmp_path / "old"
    old.mkdir()
    for name in ("001_init.sql", "002_research.sql", "003_refresh_and_calendar.sql"):
        shutil.copy(trip_db.MIGRATIONS_DIR + "/" + name, old / name)
    conn = sqlite3.connect(str(tmp_path / "trip.db"))
    migrate.run(conn, str(old))
    conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('places', 'p1', 'u', 'e', '{\"Name\": \"Contramar\"}')")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('days', 'd1', NULL, NULL, '{}')")
    migrate.run(conn, trip_db.MIGRATIONS_DIR)
    assert conn.execute("SELECT props FROM pages WHERE id = 'p1'").fetchone()[0] == '{"Name": "Contramar"}'
    conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('days', 'd1', NULL, NULL, '{}')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('dayz', 'd2', NULL, NULL, '{}')")
    conn.close()


class TestReservationStatus:
    W = booking.Window(None, None)

    @pytest.mark.parametrize("status,expected", [
        ("Booked", "booked"), ("Reconfirmed", "booked"), ("Requested", "pending"), ("Waitlist", "pending"),
        ("Walk-in", "none-needed"), ("Not needed", "none-needed"), ("Sold out", "sold-out"),
        ("Cancelled", "cancelled"),
    ])
    def test_says_more_than_the_booking_column(self, status, expected):
        assert booking.check("To book", date(2026, 10, 29), self.W, TODAY, "", status).status == expected

    def test_not_booked_and_empty_fall_back_to_the_window(self):
        window = booking.read_window("book 1–2+ weeks ahead for weekends")
        for status in ("Not booked", None, ""):
            assert booking.check("To book", date(2026, 10, 24), window, TODAY, "", status).status == "late"


def stop(sid, name, res, notes=""):
    return {"id": sid, "name": name, "date": "2026-11-01", "notes": notes, "reservation": res}


SARTORIA = stop("sartoria", "Sartoria", {
    "status": "Booked", "policy": "Free until 24h before; MX$500 pp after.",
    "cancel_by": {"date": "2026-10-31", "minute": 20 * 60 + 30}, "reconfirm_by": None},
    notes="Cancel by Sat Oct 31 to avoid the fee.")
EM = stop("em", "Em", {"status": "Booked", "contact": "+52 55 5010 2030",
                       "reconfirm_by": {"date": "2026-10-26", "minute": 21 * 60 + 30}, "cancel_by": None},
          notes="RECONFIRM 48h ahead (by Mon Oct 26).")


class TestDeadlines:
    def test_the_columns_win_and_the_same_sentence_is_not_said_twice(self):
        found = reminders.collect([SARTORIA, EM], TODAY)
        assert [(r["stop"], r["kind"], r["date"], r["minute"]) for r in found] == [
            ("Em", "reconfirm", "2026-10-26", 1290), ("Sartoria", "cancel", "2026-10-31", 1230)]
        assert "MX$500" in found[1]["text"]
        assert "+52 55 5010 2030" in found[0]["text"]

    def test_a_cancel_by_is_a_term_unless_the_notes_make_it_a_task(self):
        rosetta = stop("rosetta", "Rosetta", {"status": "Booked", "policy": "Free until 24h before.",
                                              "cancel_by": {"date": "2026-10-26", "minute": 885}, "reconfirm_by": None})
        madre = stop("madre", "Madre Café", {"status": "Booked", "cancel_by": {"date": "2026-10-31", "minute": None},
                                             "reconfirm_by": None},
                     notes="Cancel whichever isn't used by Sat Oct 31.")
        found = {r["stop"]: r for r in reminders.collect([rosetta, madre], TODAY)}
        assert found["Rosetta"]["task"] is False
        assert (found["Madre Café"]["task"], found["Madre Café"]["text"]) == (
            True, "Cancel whichever isn't used by Sat Oct 31.")

    def test_reconfirmed_is_done(self):
        done = stop("em", "Em", {**EM["reservation"], "status": "Reconfirmed"})
        assert reminders.structured(done) == []

    def test_the_digest_says_tasks_only(self):
        from apps.trip import digest
        plan_ = {"synced": True, "to_book": [],
                 "trip": {"name": "Mexico City", "start": "2026-10-23", "end": "2026-11-02"},
                 "reminders": [
                     {"stop": "Rosetta", "stop_id": "r", "date": "2026-10-19", "days_left": 1, "kind": "cancel",
                      "task": False, "text": "Last moment to cancel."},
                     {"stop": "Em", "stop_id": "e", "date": "2026-10-19", "days_left": 1, "kind": "reconfirm",
                      "task": True, "text": "Reconfirm the booking."}]}
        title, body = digest.compose(plan_, TODAY)
        assert "Em" in body and "Rosetta" not in body
        assert title == "Mexico City: 1 thing to do"

    def test_notes_still_count_where_the_columns_are_empty(self):
        madre = stop("madre", "Madre Café", {"status": "Booked", "cancel_by": None, "reconfirm_by": None},
                     notes="Cancel whichever isn't used by Sat Oct 31.")
        assert [r["kind"] for r in reminders.collect([madre], TODAY)] == ["note"]

    def test_nothing_to_cancel_on_a_canceled_booking(self):
        gone = stop("gone", "Gone", {"status": "Cancelled", "cancel_by": {"date": "2026-10-30", "minute": None}})
        assert reminders.structured(gone) == []

    def test_the_plan_reads_notions_utc_into_the_trips_clock(self, configured):
        rows = [("itinerary", "s", {"Stop": "Sartoria", "Booking": "Booked", "Reservation status": "Booked",
                                    "Date": {"start": "2026-11-02T02:30:00.000Z"},
                                    "Cancel by": {"start": "2026-11-01T02:30:00.000Z"},
                                    "Confirmation #": "153071", "Platform": "OpenTable", "Party size": 2})]
        conn = trip_db.connect()
        for source, pid, props in rows:
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, NULL, NULL, ?)", (source, pid, json.dumps(props)))
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                     "VALUES ('2026-10-18T10:00:00Z', 1, 'Mexico City', '[]')")
        conn.commit()
        conn.close()
        payload = plan.build(TODAY)
        s = payload["days"][0]["stops"][0]
        assert s["date"] == "2026-11-01"
        assert s["reservation"]["cancel_by"] == {"date": "2026-10-31", "minute": 1230}
        assert (s["reservation"]["number"], s["reservation"]["platform"], s["reservation"]["party"]) == (
            "153071", "OpenTable", 2)
        assert payload["reminders"][0]["kind"] == "cancel"


def test_a_cancel_by_lands_in_the_calendar_at_its_own_time():
    events = calendar_sync.desired({"days": [], "reminders": [
        {"stop": "Sartoria", "stop_id": "s", "date": "2026-10-31", "minute": 1230, "kind": "cancel", "task": False,
         "text": "Last moment to cancel."},
        {"stop": "Sartoria", "stop_id": "s", "date": "2026-10-31", "minute": None, "kind": "note", "text": "x"},
    ]}, TODAY)
    cancel = events["deadline:s:2026-10-31:cancel"]
    assert cancel["summary"] == "Cancel by: Sartoria"
    assert cancel["start"]["dateTime"].startswith("2026-10-31T20:30")
    assert events["deadline:s:2026-10-31"]["start"]["dateTime"].startswith("2026-10-31T10:00")
    # A term is on the calendar silently; a task rings.
    assert cancel["reminders"]["overrides"] == []
    assert events["deadline:s:2026-10-31"]["reminders"]["overrides"]
