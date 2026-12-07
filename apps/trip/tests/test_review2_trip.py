"""The second pre-deploy review's findings on the Trip fixes (2026-11-12), each pinned by a test that failed
before its fix. Ids are the reviewer's (review2-trip.md): M1-M3, L1-L11 (the web ones are in
web/src/sections/trip/tripReview2.test.jsx)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from apps.trip import config, creation, db as trip_db, discovery, template, trips
from apps.trip.tests.fake_notion import TRAVEL_PLANS
from apps.trip.tests.test_review_creation import LISBON, days_source, rows_in
from apps.trip.tests.test_trip_create import (  # noqa: F401  (the fixtures and helpers)
    REQUEST, TODAY, TestSetUpPlanning, conn, fake, make, state_of)
from core.notion import NotionError, b_paragraph, p_date, p_title


def _day_rows(fake, source):
    return {fake._plain(p["properties"]["Day"]): p for p in fake.pages.values()
            if p["parent"].get("data_source_id") == source}


# ── M1: a retitled row, or one with words in its page, is the owner's ────────────────────────────

class TestADateChangeKeepsRowsYouWroteIn:
    def test_a_row_you_retitled_stays_and_the_answer_says_why(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        rows = _day_rows(fake, source)
        fake.update_page(rows["Tue Dec 1"]["id"], {"Day": p_title("Arrive - dinner at Ana's")})
        got = creation.update(fake, out["id"], {"start": "2026-12-02", "end": "2026-12-04"})["days"]
        assert rows["Tue Dec 1"]["in_trash"] is False
        assert [k["reason"] for k in got["kept"]] == ["you renamed it"] and got["removed"] == 0

    def test_a_row_with_words_in_its_page_stays_and_the_answer_says_why(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        rows = _day_rows(fake, source)
        fake.children[rows["Wed Dec 2"]["id"]] = [{"id": "blk1", "type": "paragraph", **b_paragraph("Call the hotel")}]
        got = creation.update(fake, out["id"], {"start": "2026-12-03", "end": "2026-12-06"})["days"]
        assert rows["Wed Dec 2"]["in_trash"] is False
        assert [k["reason"] for k in got["kept"]] == ["something is written in it"]

    def test_an_untouched_row_still_goes_and_only_candidates_are_read(self, fake, conn):
        out, _ = make(fake, start="2026-12-01", end="2026-12-04")
        source = days_source(fake, out["id"])
        rows = _day_rows(fake, source)
        reads_before = fake.made(r"GET /blocks/.*/children")
        got = creation.update(fake, out["id"], {"start": "2026-12-03", "end": "2026-12-06"})["days"]
        assert got["removed"] == 2 and rows["Tue Dec 1"]["in_trash"] and rows["Wed Dec 2"]["in_trash"]
        # One page read for each row that was about to go, none for the rows that stay.
        assert fake.made(r"GET /blocks/.*/children") - reads_before == 2


# ── M2: a retried Create must not disagree with Notion ────────────────────────────────────────────

class TestARetriedCreateWithAnEditedFormIsRefused:
    def test_after_a_lost_answer_an_edited_retry_names_what_the_row_says(self, fake, conn):
        fake.fail(r"POST /pages", status=502, times=1, after_write=True)
        with pytest.raises(NotionError):
            creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        pages, dbs = len(fake.pages), len(fake.databases)
        with pytest.raises(creation.Invalid) as err:
            creation.create(fake, {**REQUEST, "request_id": "tap-9", "name": "Lyon",
                                   "start": "2027-05-01", "end": "2027-05-03"})
        assert "Paris" in str(err.value) and "Edit trip" in str(err.value)
        assert (len(fake.pages), len(fake.databases)) == (pages, dbs)       # nothing was made for May
        assert conn.execute("SELECT COUNT(*) FROM trips WHERE name = 'Lyon'").fetchone()[0] == 0

    def test_after_a_lost_answer_the_same_retry_carries_on(self, fake, conn):
        fake.fail(r"POST /pages", status=502, times=1, after_write=True)
        with pytest.raises(NotionError):
            creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        again = creation.create(fake, {**REQUEST, "request_id": "tap-9"})
        assert again["created"] is True
        assert conn.execute("SELECT name, start_date FROM trips WHERE id = ?", (again["id"],)).fetchone()["name"] == "Paris"
        assert len([p for p in fake.pages.values() if fake._plain(p["properties"].get("Name") or {}) == "Paris"]) == 1

    def test_a_tapped_twice_create_with_an_edited_form_is_refused_too(self, fake, conn):
        first = creation.create(fake, {**REQUEST, "request_id": "tap-1"})
        with pytest.raises(creation.Invalid) as err:
            creation.create(fake, {**REQUEST, "request_id": "tap-1", "name": "Lyon", "start": "2027-05-01", "end": "2027-05-03"})
        assert "Paris" in str(err.value)
        assert creation.create(fake, {**REQUEST, "request_id": "tap-1"})["id"] == first["id"]     # the same form: the same trip


# ── L8: Set up planning never disagrees with the row's own columns ────────────────────────────────

class TestSetUpPlanningDoesNotOverrideTheRow:
    def test_an_extra_that_disagrees_with_a_filled_column_is_refused(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
        with pytest.raises(creation.Invalid) as err:
            creation.set_up_planning(fake, page_id, {"timezone": "Europe/Madrid"})
        assert "Europe/Lisbon" in str(err.value) and "Notion" in str(err.value)
        assert conn.execute("SELECT timezone FROM trips WHERE id = ?", (page_id,)).fetchone()["timezone"] == "Europe/Lisbon"

    def test_an_extra_for_a_blank_column_or_the_same_value_is_taken(self, fake, conn):
        page_id = TestSetUpPlanning().idea(fake, conn, Currency=("rich_text", "EUR"),
                                           Home_base=("place", {"lat": 38.72, "lon": -9.14, "name": "Flat"}))
        out = creation.set_up_planning(fake, page_id, {"timezone": "Europe/Lisbon", "currency": "EUR"})
        assert out["setup"]["state"] == "done"


# ── L6: the currency list ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code", ["XCG", "ZWG", "EUR", "USD", "MXN"])
def test_currencies_in_use_are_accepted(code):
    assert config.currency_ok(code)


# ── L7: an edit in Notion ends a trip's rest after failed syncs ───────────────────────────────────

class TestAnEditEndsTheRestAfterFailedSyncs:
    def failed(self, conn, trip_id, when):
        for i in range(discovery.FAILING_AFTER):
            conn.execute("INSERT INTO syncs (trip_id, ok, started_at) VALUES (?, 0, ?)",
                         (trip_id, when.strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.commit()

    def trip(self, conn, edited):
        conn.execute("INSERT INTO trips (id, name, start_date, end_date, kind, timezone, currency, home_lat, home_lon, "
                     "itinerary_ds, places_ds, row_edited, last_synced_at) VALUES ('t1', 'Lisbon', '2026-11-10', '2026-11-20', "
                     "'planned', 'Europe/Lisbon', 'EUR', 1, 1, 'i', 'p', ?, '2026-11-11T10:00:00Z')", (edited,))
        conn.commit()

    def test_three_failures_rest_the_trip(self, conn):
        now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
        self.trip(conn, "2026-11-11T09:00:00.000Z")
        self.failed(conn, "t1", now - timedelta(minutes=30))
        assert discovery._failing(conn, "t1", now) is True

    def test_an_edit_after_the_last_failure_ends_the_rest(self, conn):
        now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
        self.trip(conn, "2026-11-11T11:45:00.000Z")                 # edited after the failures began
        self.failed(conn, "t1", now - timedelta(minutes=30))
        assert discovery._failing(conn, "t1", now) is False


# ── L10: the warning for a bad Time zone column says what the app does ────────────────────────────

def test_a_bad_time_zone_column_says_the_app_keeps_its_earlier_zone(fake, conn):
    page_id = TestSetUpPlanning().idea(fake, conn, **LISBON)
    fake.pages[page_id]["properties"]["Time zone"] = fake._prop("rich_text", "Lisboa/Nowhere")
    fake.pages[page_id]["last_edited_time"] = "2026-11-12T00:00:00.000Z"
    discovery.watch(fake, TODAY)
    warning = conn.execute("SELECT value FROM settings WHERE key = ?", (trips.WARNING_KEY + page_id,)).fetchone()["value"]
    assert "keeps using Europe/Lisbon" in warning and "Mexico City" not in warning


# ── L11: a look that finishes after Create wrote the databases must not blank them ────────────────

def test_a_stale_look_never_blanks_the_ids_a_setup_in_progress_wrote(fake, conn):
    out, row = make(fake)
    assert row["itinerary_ds"] and row["places_ds"]
    conn.execute("UPDATE trips SET setup = json_set(setup, '$.state', 'running') WHERE id = ?", (out["id"],))
    conn.commit()
    page = fake.pages[out["id"]]
    from apps.trip.notion import flatten
    discovery._upsert(conn, {"id": out["id"], "url": None, "edited": page["last_edited_time"],
                             "props": flatten(page)["props"]}, "Paris", {"start": "2026-12-01", "end": "2026-12-04"},
                      {"itinerary": None, "places": None, "modules": []})
    after = conn.execute("SELECT itinerary_ds, places_ds FROM trips WHERE id = ?", (out["id"],)).fetchone()
    assert after["itinerary_ds"] == row["itinerary_ds"] and after["places_ds"] == row["places_ds"]


# ── L2 and L4: the Home base's address ────────────────────────────────────────────────────────────

def _callouts(fake, page_id):
    out = []
    for block in fake.block_children(page_id):
        body = block.get(block.get("type") or "") or {}
        text = "".join(p.get("plain_text") or "" for p in body.get("rich_text") or [])
        if block.get("type") == "callout":
            out.append(text)
    return out


class TestChangingTheHomeBaseChangesTheAddressOnThePage:
    NEW = {"lat": 48.9, "lon": 2.4, "label": "Other flat", "address": "5 Rue Oberkampf, Paris"}

    def test_the_callout_the_app_wrote_is_rewritten_with_the_new_address(self, fake, conn):
        out, _ = make(fake)
        assert _callouts(fake, out["id"]) == ["Staying at 12 Rue de Rivoli, Paris · booked on Airbnb"]
        got = creation.update(fake, out["id"], {"home": self.NEW})
        assert _callouts(fake, out["id"]) == ["Staying at 5 Rue Oberkampf, Paris"]
        assert got["home_callout"] == "rewritten"

    def test_a_callout_he_edited_himself_is_left_alone_and_the_answer_says_so(self, fake, conn):
        out, _ = make(fake)
        for block in fake.children[out["id"]]:
            if block.get("type") == "callout":
                block["callout"]["rich_text"] = [{"type": "text", "plain_text": "Staying at Hotel Paris, room 4", "text": {"content": "x"}}]
        got = creation.update(fake, out["id"], {"home": self.NEW})
        assert _callouts(fake, out["id"]) == ["Staying at Hotel Paris, room 4"]
        assert got["home_callout"] == "left"

    def test_a_change_that_keeps_the_address_touches_no_block(self, fake, conn):
        out, _ = make(fake)
        before = fake.made(r"(PATCH|DELETE) /blocks")
        got = creation.update(fake, out["id"], {"home": {**self.NEW, "address": "12 Rue de Rivoli, Paris"}})
        assert fake.made(r"(PATCH|DELETE) /blocks") == before and got.get("home_callout") is None


class TestTheAddressSurvivesAnUndo:
    def test_the_list_carries_the_address_for_a_trip_the_app_made(self, fake, conn):
        out, _ = make(fake)
        item = next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == out["id"])
        assert item["settings"]["home"]["address"] == "12 Rue de Rivoli, Paris"

    def test_a_home_change_that_names_no_address_keeps_the_one_on_the_row(self, fake, conn):
        out, _ = make(fake)
        creation.update(fake, out["id"], {"home": {"lat": 48.9, "lon": 2.4, "label": "Back"}})     # no `address` key at all
        place = fake.pages[out["id"]]["properties"]["Home base"]
        assert (place.get("place") or place.get("value") or place).get("address") == "12 Rue de Rivoli, Paris"
