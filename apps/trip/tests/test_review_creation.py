"""The pre-deploy review's findings on making and changing a trip (2026-11-11), each pinned by a test
that failed before its fix. Ids are the reviewer's (review-trip-creation.md): M1-M3, L1-L8.

Run against `FakeNotion`, extended to answer the way the review said real Notion does: filters, a 400
on an edit of something already in the trash, a 100-option limit on a select, block deletes.
"""

from __future__ import annotations

import json
import threading
from datetime import date

import httpx
import pytest

from apps.trip import creation, discovery, notion, template, trips
from apps.trip.notion import NotionError
from apps.trip.tests.fake_notion import TRAVEL_PLANS
from apps.trip.tests.test_trip_create import (  # noqa: F401  (the fixtures and helpers)
    REQUEST, TODAY, TestSetUpPlanning, conn, fake, make, state_of)
from core.notion import p_date, p_title, p_text

LISBON = {"Time_zone": ("rich_text", "Europe/Lisbon"), "Currency": ("rich_text", "EUR"),
          "Home_base": ("place", {"lat": 38.72, "lon": -9.14, "name": "Flat", "address": "Rua Augusta 1, Lisbon"})}


def rows_in(fake, source_id):
    return sorted(fake.page_titles(source_id))


def days_source(fake, trip_id):
    return fake.source_named("Trip days", trip_id)["id"]


def travel_plans_rows(fake):
    return [p for p in fake.pages.values() if p["parent"].get("data_source_id") == TRAVEL_PLANS and not p["in_trash"]]


# ── M3: a change of dates must not trash what the app did not make, or anything with content ──────

class TestChangingDatesNeverTrashesWhatIsNotTheApps:
    def adopted_lisbon(self, fake, conn):
        """Lisbon, made in Notion by hand, with his own Trip days database: a dated note and an undated one."""
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        mine = fake.create_database(page_id, "Trip days", template.properties_body("days"))
        source = mine["data_sources"][0]["id"]
        fake.create_page(source, {"Day": p_title("Packing list")})
        fake.create_page(source, {"Day": p_title("Mar 1 his notes"), "Date": p_date("2027-03-01")})
        creation.set_up_planning(fake, page_id)
        return page_id, source

    def test_his_own_trip_days_database_is_never_trashed_from(self, fake, conn):
        page_id, source = self.adopted_lisbon(fake, conn)
        out = creation.update(fake, page_id, {"start": "2027-03-02", "end": "2027-03-05"})
        assert "Packing list" in rows_in(fake, source) and "Mar 1 his notes" in rows_in(fake, source)
        assert out["days"]["removed"] == 0

    def test_a_row_with_something_written_in_it_stays_and_the_answer_says_so(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        first = next(p for p in fake.pages.values() if p["parent"].get("data_source_id") == source
                     and fake._plain(p["properties"]["Day"]) == "Tue Dec 1")
        fake.update_page(first["id"], {"Headline": p_text("Arrive and walk")})
        got = creation.update(fake, out["id"], {"start": "2026-12-03", "end": "2026-12-06"})["days"]
        assert first["in_trash"] is False
        assert [k["day"] for k in got["kept"]] == ["2026-12-01"]
        assert got["removed"] == 1                         # Dec 2 was empty and made by the app

    def test_an_undated_row_in_the_apps_own_database_is_never_trashed(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        fake.create_page(source, {"Day": p_title("Notes to self")})                 # the owner adds one by hand
        creation.update(fake, out["id"], {"start": "2026-12-08", "end": "2026-12-11"})
        assert "Notes to self" in rows_in(fake, source)

    def test_a_row_the_owner_added_with_a_date_is_not_the_apps_to_trash(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        fake.create_page(source, {"Day": p_title("Dinner with Ana"), "Date": p_date("2026-12-02")})
        creation.update(fake, out["id"], {"start": "2026-12-08", "end": "2026-12-11"})
        assert "Dinner with Ana" in rows_in(fake, source)

    def test_empty_rows_the_app_made_still_go_when_the_trip_moves(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        got = creation.update(fake, out["id"], {"start": "2026-12-08", "end": "2026-12-11"})["days"]
        assert got["removed"] == 4 and got["added"] == 4 and got["kept"] == []
        assert rows_in(fake, source) == ["Fri Dec 11", "Thu Dec 10", "Tue Dec 8", "Wed Dec 9"]


# ── M1 / M2: one trip per request, even when an answer is lost or two taps race ────────────────────

class TestOneTripPerRequest:
    def test_a_lost_answer_on_the_row_then_create_again_makes_one_row(self, fake, conn):
        fake.fail(r"POST /pages", status=502, times=1, after_write=True)          # the row lands; the answer is lost
        with pytest.raises(NotionError):
            creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        again = creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        assert len(travel_plans_rows(fake)) == 1
        assert again["id"] == travel_plans_rows(fake)[0]["id"]
        assert state_of(conn, again["id"])["by_app"] is True and again["setup"]["state"] == "done"

    def test_the_found_row_is_the_apps_to_trash(self, fake, conn):
        fake.fail(r"POST /pages", status=502, times=1, after_write=True)
        with pytest.raises(NotionError):
            creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        again = creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        assert creation.trash(fake, again["id"])["trashed"] is True
        assert travel_plans_rows(fake) == []

    def test_a_row_of_the_owners_with_the_same_name_and_dates_is_never_taken_for_it(self, fake, conn):
        fake.sources[TRAVEL_PLANS]["properties"].update({"App id": fake._schema("App id", "rich_text", {})})
        fake.add_trip_row("Paris", "2026-12-01", "2026-12-04")                       # his own, no marker
        out = creation.create(fake, {**REQUEST, "request_id": "tap-1"})
        assert len(travel_plans_rows(fake)) == 2 and state_of(conn, out["id"])["created"]["page"] is True

    def test_two_creates_at_once_with_one_request_id_make_one_trip(self, fake, conn, monkeypatch):
        entered, release = threading.Event(), threading.Event()
        real = fake.create_page

        def slow(source, properties, children=None):
            entered.set()
            assert release.wait(5)
            return real(source, properties, children)

        monkeypatch.setattr(fake, "create_page", slow)
        first: dict = {}
        thread = threading.Thread(target=lambda: first.update(creation.create(fake, {**REQUEST, "request_id": "tap-7"})))
        thread.start()
        assert entered.wait(5)
        try:
            second = creation.create(fake, {**REQUEST, "request_id": "tap-7"})       # the second tap, while the first is in Notion
        except creation.Invalid as exc:
            second = {"refused": str(exc)}
        release.set()
        thread.join(5)
        assert len(travel_plans_rows(fake)) == 1
        assert "refused" in second or second.get("created") is False
        assert first["created"] is True

    def test_a_request_id_is_written_into_the_row_and_travel_plans_gets_a_column_for_it(self, fake, conn):
        out = creation.create(fake, {**REQUEST, "request_id": "tap-3"})
        assert "App id" in fake.sources[TRAVEL_PLANS]["properties"]
        assert fake._plain(fake.pages[out["id"]]["properties"]["App id"]) == "tap-3"

    def test_without_a_request_id_nothing_is_written_to_the_column(self, fake, conn):
        out = creation.create(fake, REQUEST)
        assert not fake._plain(fake.pages[out["id"]]["properties"].get("App id") or {})


# ── L1 / L2: the watcher and a create racing ────────────────────────────────────────────────────

class TestTheWatcherAndACreateRacing:
    def test_a_trip_created_while_the_watcher_is_looking_is_not_marked_gone(self, fake, conn, monkeypatch):
        fake.add_trip_row("Maui", "2027-01-01", "2027-01-05")           # an answer with no rows at all is never believed
        made = {}
        real_query = fake.query

        def query_then_create(source, filter=None):
            rows = list(real_query(source, filter))                       # the watcher's rows, taken first
            if source == TRAVEL_PLANS and not made:
                made["started"] = True
                made.update(creation.create(fake, REQUEST))               # then someone taps Create
            return iter(rows)

        monkeypatch.setattr(fake, "query", query_then_create)
        discovery.watch(fake, TODAY)
        assert conn.execute("SELECT gone_at FROM trips WHERE id = ?", (made["id"],)).fetchone()["gone_at"] is None

    def test_a_row_that_really_left_notion_is_still_marked_gone(self, fake, conn):
        page_id = fake.add_trip_row("Maui", "2027-01-01", "2027-01-05")
        fake.add_trip_row("Kyoto", "2027-03-01", "2027-03-09")           # another row stays, so the answer is not empty
        discovery.watch(fake, TODAY)
        fake.pages[page_id]["in_trash"] = True
        discovery.watch(fake, TODAY)
        assert conn.execute("SELECT gone_at FROM trips WHERE id = ?", (page_id,)).fetchone()["gone_at"] is not None

    def test_an_answer_with_no_rows_marks_nothing_gone(self, fake, conn):
        page_id = fake.add_trip_row("Maui", "2027-01-01", "2027-01-05")
        discovery.watch(fake, TODAY)
        fake.pages[page_id]["in_trash"] = True                           # a lost permission reads as no rows at all
        discovery.watch(fake, TODAY)
        assert conn.execute("SELECT gone_at FROM trips WHERE id = ?", (page_id,)).fetchone()["gone_at"] is None

    def test_a_trip_the_app_is_still_setting_up_is_not_marked_gone_for_missing_from_the_rows(self, fake, conn):
        out, _ = make(fake)
        fake.add_trip_row("Kyoto", "2027-03-01", "2027-03-09")           # the answer is not empty
        fake.pages[out["id"]]["in_trash"] = True                         # and does not hold the trip being made
        state = creation.record(conn, out["id"])
        creation._save(conn, out["id"], {**state, "state": "running"})
        discovery.watch(fake, TODAY)
        assert conn.execute("SELECT gone_at FROM trips WHERE id = ?", (out["id"],)).fetchone()["gone_at"] is None

    def test_the_watcher_inserting_the_row_between_the_create_and_the_save_does_not_break_it(self, fake, conn, monkeypatch):
        real = fake.create_page

        def create_then_watch(source, properties, children=None):
            page = real(source, properties, children)
            if source == TRAVEL_PLANS:
                discovery.watch(fake, TODAY)                              # the watcher reads the new row first
            return page

        monkeypatch.setattr(fake, "create_page", create_then_watch)
        out = creation.create(fake, REQUEST)
        assert out["created"] is True and out["setup"]["state"] == "done"
        assert state_of(conn, out["id"])["by_app"] is True


# ── L3 / L4: adopting a row the owner made ───────────────────────────────────────────────────────

class TestAdoptingAnOwnersRow:
    def test_his_status_is_not_overwritten(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, Status=("select", {"name": "Booked"}), **LISBON)
        creation.set_up_planning(fake, page_id)
        assert fake.pages[page_id]["properties"]["Status"]["select"]["name"] == "Booked"

    def test_a_blank_status_is_filled(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        creation.set_up_planning(fake, page_id)
        assert fake.pages[page_id]["properties"]["Status"]["select"]["name"] == "Planning"

    def test_a_name_or_dates_in_the_extras_do_not_override_the_row(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        creation.set_up_planning(fake, page_id, {"name": "Elsewhere", "start": "2030-01-01", "end": "2030-01-09"})
        row = conn.execute("SELECT name, start_date, end_date FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert (row["name"], row["start_date"], row["end_date"]) == ("Lisbon", "2027-03-01", "2027-03-05")
        assert len(rows_in(fake, days_source(fake, page_id))) == 5

    def test_a_database_the_app_made_whose_answer_was_lost_is_still_the_apps_on_trash(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        theirs = fake.create_database(page_id, "Places", template.properties_body("places"))
        fake.fail(r"POST /databases", times=1, after_write=True)                 # Itinerary lands, the answer is lost
        out = creation.set_up_planning(fake, page_id)
        assert out["setup"]["state"] == "failed"
        creation.retry(fake, page_id)
        creation.trash(fake, page_id)
        assert fake.source_named("Itinerary", page_id) is None                   # the app's: trashed
        assert fake.databases[theirs["id"]]["in_trash"] is False                 # his: left


# ── L5 / L6: Trash ───────────────────────────────────────────────────────────────────────────────

class TestTrash:
    def test_a_trash_that_stopped_half_way_finishes_on_the_second_try(self, fake, conn):
        fake.strict_trash = True                                                 # an edit of the trashed is a 400
        out, _ = make(fake)
        fake.fail(r"PATCH /databases", status=502, times=1, skip=2)              # the third database fails
        with pytest.raises(NotionError):
            creation.trash(fake, out["id"])
        got = creation.trash(fake, out["id"])
        assert got["trashed"] is True
        assert fake.pages[out["id"]]["in_trash"] is True
        assert all(d["in_trash"] for d in fake.databases.values() if d["parent"].get("page_id") == out["id"])

    def test_its_events_come_off_the_calendar_and_its_flights_are_let_go(self, fake, conn, monkeypatch):
        """A trashed trip kept its events, and its flights were still asked about and pushed (review 2026-12-24)."""
        from datetime import datetime, timezone

        from apps.trip import calendar_sync, flights

        out, _ = make(fake)
        other = "cccccccc-1111-2222-3333-444444444444"
        conn.execute("INSERT INTO settings (key, value) VALUES ('calendar_enabled', '1')")
        for key, trip in (("stop:a", out["id"]), ("stop:b", out["id"]), ("stop:c", other)):
            conn.execute("INSERT INTO calendar_events (key, event_id, digest, trip_id) VALUES (?, ?, 'd', ?)",
                         (key, "ev-" + key, trip))
        conn.execute("INSERT INTO bookings (message_id, kind, natural, fields_json, source, trip_id, state) VALUES "
                     "('m1', 'flight', 'n1', ?, 'jsonld', ?, 'attached')",
                     (json.dumps({"flight_number": "TP202", "from": "JFK", "to": "LIS",
                                  "departs": "2027-03-01T19:00"}), out["id"]))
        conn.commit()
        now = datetime(2027, 2, 28, 12, 0, tzinfo=timezone.utc)
        assert len(flights.tracked(conn, now, {})) == 1
        off = []

        def delete(event_id, calendar=None):
            if event_id == "ev-stop:b" and not off.count("refused"):
                off.append("refused")
                raise RuntimeError("503")
            off.append(event_id)

        monkeypatch.setattr(calendar_sync, "AUTHORIZED", lambda: True)
        monkeypatch.setattr(calendar_sync, "DELETE", delete)
        monkeypatch.setattr(calendar_sync, "reconcile", lambda *a, **k: {"message": ""})
        creation.trash(fake, out["id"])
        assert sorted(off) == ["ev-stop:a", "refused"]
        calendar_sync.after_sync(other)                                          # any later run finishes it
        assert "ev-stop:b" in off and "ev-stop:c" not in off
        assert [r["key"] for r in conn.execute("SELECT key FROM calendar_events")] == ["stop:c"]
        assert flights.tracked(conn, now, {}) == []

    def test_it_says_what_it_trashed(self, fake, conn):
        out, _ = make(fake)
        got = creation.trash(fake, out["id"])
        assert got["what"][:5] == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]
        assert got["what"][-1] == "the trip's page, and everything on it"
        assert got["row_kept"] is False

    def test_an_owners_row_keeps_its_page_and_the_apps_notes_on_it_go(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        creation.set_up_planning(fake, page_id)
        assert any(creation.START_HERE[:40] in creation._plain(b) for b in fake.children[page_id])
        got = creation.trash(fake, page_id)
        assert got["row_kept"] is True and "the trip's page, and everything on it" not in got["what"]
        assert not any(creation.START_HERE[:40] in creation._plain(b) for b in fake.children[page_id])
        assert not any("Staying at" in creation._plain(b) for b in fake.children[page_id])

    def test_setting_up_again_does_not_write_the_start_here_note_twice(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        creation.set_up_planning(fake, page_id)
        creation.trash(fake, page_id)
        creation.set_up_planning(fake, page_id)
        assert sum(creation.START_HERE[:40] in creation._plain(b) for b in fake.children[page_id]) == 1

    def test_the_real_client_counts_a_trash_that_landed_before_the_answer_was_lost(self):
        """Notion made the change, then answered 502: the re-read shows the database in the trash, which is
        exactly what was asked, so it is a success and not an error (core/notion.py `_call`)."""
        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.method)
            if request.method == "PATCH":
                return httpx.Response(502, json={"message": "bad gateway"})
            return httpx.Response(200, json={"object": "database", "id": "d1", "in_trash": True})

        client = notion.Client(secret="t", http=httpx.Client(transport=httpx.MockTransport(handler)))
        got = client.trash_database("d1")
        assert got["in_trash"] is True and seen == ["PATCH", "GET"]


# ── L7: a trip of more than 100 days ─────────────────────────────────────────────────────────────

class TestALongTrip:
    def test_day_options_are_never_more_than_notion_takes(self):
        assert len(template.day_options(date(2027, 1, 1), date(2027, 4, 20))) <= 100        # 110 days

    def test_a_110_day_trip_is_made(self, fake, conn):
        out = creation.create(fake, {**REQUEST, "start": "2027-01-01", "end": "2027-04-20"})
        assert out["setup"]["state"] == "done"
        assert len(rows_in(fake, days_source(fake, out["id"]))) == 110


# ── L8: what is typed into Notion is checked ─────────────────────────────────────────────────────

class TestWhatNotionHoldsIsChecked:
    def idea(self, fake, **columns):
        return TestSetUpPlanning().idea(fake, None, **columns)

    def test_a_time_zone_typed_wrong_is_not_kept_and_the_list_says_so(self, fake, conn):
        page_id = self.idea(fake, Time_zone=("rich_text", "Paris"), Currency=("rich_text", "EUR"))
        row = conn.execute("SELECT timezone FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert row["timezone"] is None
        item = next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == page_id)
        assert "Paris" in item["settings"]["warning"] and "time zone" in item["settings"]["warning"].lower()

    def test_a_trip_with_no_time_zone_says_it_reads_as_mexico_city(self, fake, conn):
        page_id = self.idea(fake)
        item = next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == page_id)
        assert "Mexico City" in item["settings"]["warning"]

    def test_a_warning_clears_once_the_column_is_right(self, fake, conn):
        page_id = self.idea(fake, Time_zone=("rich_text", "Paris"))
        fake.pages[page_id]["properties"]["Time zone"] = fake._prop("rich_text", "Europe/Paris")
        fake.pages[page_id]["last_edited_time"] = "2026-11-12T00:00:00.000Z"
        discovery.watch(fake, TODAY)
        row = conn.execute("SELECT timezone FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert row["timezone"] == "Europe/Paris"
        item = next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == page_id)
        assert "Paris" not in (item["settings"].get("warning") or "")

    @pytest.mark.parametrize("over,word", [({"timezone": "Factory"}, "time zone"), ({"timezone": "localtime"}, "time zone"),
                                          ({"currency": "ZZZ"}, "currency"), ({"name": "Pa\x00ris"}, "characters")])
    def test_the_odd_values_that_got_through_are_refused(self, over, word):
        with pytest.raises(creation.Invalid) as err:
            creation.validate({**REQUEST, **over})
        assert word in str(err.value)

    def test_real_zones_and_currencies_still_pass(self):
        for zone in ("Europe/Paris", "America/Argentina/Buenos_Aires", "UTC", "Asia/Kolkata"):
            assert creation.validate({**REQUEST, "timezone": zone})["timezone"] == zone
        for code in ("EUR", "usd", "MXN", "JPY", "CHF"):
            assert creation.validate({**REQUEST, "currency": code})["currency"] == code.upper()
