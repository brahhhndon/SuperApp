"""Undo for a stop removed or marked booked, against the Notion that lives in memory (fake_notion.py).

What is under test: the page goes back as it was, the app's copy with it, and an Undo never writes over what
someone changed in between.
"""

import copy
import json
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import calendar_sync, edits
from apps.trip import db as trip_db
from apps.trip.routes import api_router
from apps.trip.tests.fake_notion import FakeNotion
from core import access

ITIN = "6e2f0b22-0123-4567-89ab-cdef01234567"
PLACES = "7e3f0c33-0123-4567-89ab-cdef01234567"
COLUMNS = {"Stop": "title", "Day": "select", "Order": "number", "Booking": "select", "Kind": "select",
           "Time": "rich_text", "Date": "date", "Notes": "rich_text", "Reservation status": "select",
           "Confirmation": "rich_text"}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", PLACES)
    trip_db.boot()
    notion = FakeNotion()
    notion.add_source(ITIN, "Itinerary", {name: {"type": kind, kind: {}} for name, kind in COLUMNS.items()})
    notion.followed = []
    monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: notion.followed.append(trip_id))
    monkeypatch.setattr(edits, "Client", lambda: notion)
    return notion


@pytest.fixture
def api(fake):
    app = FastAPI()
    app.include_router(api_router, prefix="/api/trip")
    return TestClient(app)


def held(stop_id):
    conn = trip_db.connect()
    try:
        row = conn.execute("SELECT props FROM pages WHERE source = 'itinerary' AND id = ?", (stop_id,)).fetchone()
        return json.loads(row["props"]) if row else None
    finally:
        conn.close()


def a_stop(name="Museum", **more):
    return edits.create_stop("2026-10-27", name=name, clock="10:00", notes="Ask for the garden", **more)["id"]


def patches(fake):
    return [body for method, _, body in fake.calls if method == "PATCH"]


class TestRestoreARemovedStop:
    def test_comes_out_of_the_trash_and_back_into_the_copy(self, fake, api):
        stop = a_stop()
        before = held(stop)
        assert api.delete("/api/trip/stops/" + stop).status_code == 200
        assert fake.pages[stop]["in_trash"] and held(stop) is None
        fake.followed.clear()
        answer = api.post("/api/trip/stops/{}/restore".format(stop))
        assert answer.status_code == 200
        assert fake.pages[stop]["in_trash"] is False
        assert held(stop) == before
        assert len(fake.followed) == 1                       # the calendar follows
        assert patches(fake)[-1] == {"in_trash": False}      # and not one column was written
        # It is still one the app added, so it can be removed again.
        assert api.delete("/api/trip/stops/" + stop).status_code == 200

    def test_only_a_stop_the_app_added(self, fake, api):
        page = fake.create_page(ITIN, {"Stop": {"title": edits.text("His own")}})["id"]
        fake.pages[page]["in_trash"] = True
        answer = api.post("/api/trip/stops/{}/restore".format(page))
        assert answer.status_code == 400 and "Notion" in answer.json()["detail"]
        assert fake.pages[page]["in_trash"] is True and patches(fake) == []

    def test_one_already_put_back_in_notion_is_read_and_not_written(self, fake, api):
        """Restored and edited in Notion before the Undo: his words there stay, and the copy takes them."""
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        fake.pages[stop]["in_trash"] = False
        fake.pages[stop]["properties"]["Notes"] = fake._prop("rich_text", "Newer words")
        written = len(patches(fake))
        assert api.post("/api/trip/stops/{}/restore".format(stop)).status_code == 200
        assert len(patches(fake)) == written
        assert held(stop)["Notes"] == "Newer words"

    def test_one_deleted_for_good_says_so(self, fake, api):
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        del fake.pages[stop]
        answer = api.post("/api/trip/stops/{}/restore".format(stop))
        assert answer.status_code == 400 and "no longer in Notion's trash" in answer.json()["detail"]
        assert held(stop) is None

    def test_notion_failing_is_a_502_and_the_copy_stays_without_it(self, fake, api):
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        fake.fail("PATCH /pages/", status=403)
        assert api.post("/api/trip/stops/{}/restore".format(stop)).status_code == 502
        assert held(stop) is None


def columns(fake, stop):
    props = fake.pages[stop]["properties"]
    return {name: edits.flatten({"properties": props})["props"].get(name)
            for name in ("Booking", "Reservation status", "Confirmation")}


class TestUndoMarkBooked:
    def book(self, api, stop, confirmation="ABC-1"):
        answer = api.post("/api/trip/stops/{}/booked".format(stop), json={"confirmation": confirmation})
        assert answer.status_code == 200
        return answer.json()["undo"]

    def undo(self, api, stop, token):
        return api.post("/api/trip/stops/{}/booked/undo".format(stop), json={"undo": token})

    def test_the_three_columns_go_back_together_the_empty_ones_empty(self, fake, api):
        stop = a_stop()
        assert columns(fake, stop) == {"Booking": "No booking needed", "Reservation status": None, "Confirmation": None}
        token = self.book(api, stop)
        assert columns(fake, stop) == {"Booking": "Booked", "Reservation status": "Booked", "Confirmation": "ABC-1"}
        fake.followed.clear()
        assert self.undo(api, stop, token).status_code == 200
        assert patches(fake)[-1] == {"properties": {"Booking": {"select": {"name": "No booking needed"}},
                                                    "Reservation status": {"select": None},
                                                    "Confirmation": {"rich_text": []}}}
        assert held(stop)["Booking"] == "No booking needed" and held(stop)["Reservation status"] is None
        assert not held(stop)["Confirmation"]
        assert len(fake.followed) == 1

    def test_what_was_there_is_notions_not_an_older_copys(self, fake, api):
        """Someone wrote in Notion since the last sync: the Undo puts back that, not what the app still held."""
        stop = a_stop()
        fake.pages[stop]["properties"].update({"Reservation status": fake._prop("select", {"name": "Requested"}),
                                               "Confirmation": fake._prop("rich_text", "asked on WhatsApp")})
        token = self.book(api, stop)
        assert self.undo(api, stop, token).status_code == 200
        assert columns(fake, stop) == {"Booking": "No booking needed", "Reservation status": "Requested",
                                       "Confirmation": "asked on WhatsApp"}

    @pytest.mark.parametrize("name,kind,raw", [("Confirmation", "rich_text", "XYZ-9"),
                                               ("Reservation status", "select", {"name": "Reconfirmed"}),
                                               ("Booking", "select", None)])
    def test_refused_when_one_of_them_was_changed_in_between(self, fake, api, name, kind, raw):
        stop = a_stop()
        token = self.book(api, stop)
        fake.pages[stop]["properties"][name] = fake._prop(kind, raw)
        now, written = columns(fake, stop), len(patches(fake))
        answer = self.undo(api, stop, token)
        assert answer.status_code == 400 and "changed after it was marked booked" in answer.json()["detail"]
        assert columns(fake, stop) == now and len(patches(fake)) == written

    def test_a_change_to_something_else_does_not_stop_it_and_is_kept(self, fake, api):
        stop = a_stop()
        token = self.book(api, stop)
        fake.pages[stop]["properties"]["Notes"] = fake._prop("rich_text", "Newer words")
        assert self.undo(api, stop, token).status_code == 200
        assert held(stop)["Notes"] == "Newer words" and held(stop)["Booking"] == "No booking needed"

    def test_only_the_last_time_it_was_marked_booked(self, fake, api):
        """Both phones marked it booked: the first one's Undo would take the other's away, and the second changed
        nothing that could go back."""
        stop = a_stop()
        first = self.book(api, stop)
        assert self.book(api, stop) is None
        assert self.undo(api, stop, first).status_code == 400
        assert columns(fake, stop)["Booking"] == "Booked"

    def test_a_stop_in_the_trash_and_a_press_nobody_made_are_refused(self, fake, api):
        stop, other = a_stop(), a_stop("Lunch")
        token = self.book(api, stop)
        assert self.undo(api, stop, "nope").status_code == 400
        assert self.undo(api, other, token).status_code == 400
        assert api.post("/api/trip/stops/{}/booked/undo".format(stop), json={}).status_code == 400
        written = len(patches(fake))
        fake.pages[stop]["in_trash"] = True
        answer = self.undo(api, stop, token)
        assert answer.status_code == 400 and "trash" in answer.json()["detail"]
        assert len(patches(fake)) == written

    def test_an_undo_whose_answer_was_lost_can_be_pressed_again(self, fake, api):
        stop = a_stop()
        token = self.book(api, stop)
        fake.fail("PATCH /pages/", status=502, after_write=True)
        assert self.undo(api, stop, token).status_code == 502
        assert self.undo(api, stop, token).status_code == 200
        assert held(stop)["Booking"] == "No booking needed"

    def test_only_the_last_few_are_kept(self, fake, api):
        for n in range(edits.BOOKED_UNDOS + 3):
            self.book(api, a_stop("Stop {}".format(n)))
        conn = trip_db.connect()
        try:
            kept = conn.execute("SELECT value FROM settings WHERE key = 'booked_undo'").fetchone()["value"]
        finally:
            conn.close()
        assert len(json.loads(kept)) == edits.BOOKED_UNDOS

    # ── No Undo where the app cannot be sure what was there before (reviews of 16e2ae1 and e44957e) ──

    BOOKED = {"Booking": ("select", {"name": "Booked"}), "Reservation status": ("select", {"name": "Booked"})}

    def press(self, api, stop, confirmation="ABC-1"):
        return api.post("/api/trip/stops/{}/booked".format(stop), json={"confirmation": confirmation})

    @pytest.mark.parametrize("again", ["ABC-1", "ABC-2"])
    def test_none_after_a_lost_answer(self, fake, api, again):
        """The write landed and its answer did not: "booked" may be the app's own doing, so it is not a before."""
        stop = a_stop()
        fake.fail("PATCH /pages/", status=502, after_write=True)
        assert self.press(api, stop).status_code == 502
        assert self.book(api, stop, again) is None
        assert columns(fake, stop) == {"Booking": "Booked", "Reservation status": "Booked", "Confirmation": again}

    def test_none_after_a_lost_answer_and_a_press_that_did_not_land(self, fake, api):
        stop = a_stop()
        fake.fail("PATCH /pages/", status=502, after_write=True)
        self.press(api, stop, "A")
        fake.fail("PATCH /pages/", status=502)
        assert self.press(api, stop, "B").status_code == 502
        assert self.book(api, stop, "C") is None

    def test_none_for_a_stop_booked_by_hand_after_a_press_was_refused(self, fake, api):
        stop = a_stop()
        fake.fail("PATCH /pages/", status=403)
        assert self.press(api, stop).status_code == 502
        fake.pages[stop]["properties"].update({n: fake._prop(k, raw) for n, (k, raw) in self.BOOKED.items()})
        fake.pages[stop]["properties"]["Confirmation"] = fake._prop("rich_text", "ABC-1")
        assert self.book(api, stop) is None

    @pytest.mark.parametrize("status", [403, 502])
    def test_a_press_that_failed_leaves_the_one_before_its_undo(self, fake, api, status):
        stop = a_stop()
        token = self.book(api, stop)
        fake.fail("PATCH /pages/", status=status)
        assert self.press(api, stop, "ABC-2").status_code == 502
        assert self.undo(api, stop, token).status_code == 200
        assert columns(fake, stop)["Booking"] == "No booking needed"

    def test_a_press_after_one_that_never_landed_keeps_what_the_page_says(self, fake, api):
        stop = a_stop()
        fake.fail("PATCH /pages/", status=502)
        assert self.press(api, stop).status_code == 502
        fake.pages[stop]["properties"]["Reservation status"] = fake._prop("select", {"name": "Waitlist"})
        assert self.undo(api, stop, self.book(api, stop)).status_code == 200
        assert columns(fake, stop)["Reservation status"] == "Waitlist"

    @pytest.mark.parametrize("rich", [
        [{"type": "text", "text": {"content": "x" * 2001, "link": None}, "plain_text": "x" * 2001}],
        [{"type": "text", "text": {"content": "x", "link": None}, "plain_text": "x"}] * 101,
        [{"type": "mention", "mention": {"type": "link_preview", "link_preview": {"url": "https://example.test/p"}},
          "plain_text": "https://example.test/p", "href": "https://example.test/p"}],
    ], ids=["a part over the limit", "too many parts", "a kind Notion does not take back"])
    def test_none_when_the_confirmation_could_not_go_back_as_it_was(self, fake, api, rich):
        stop = a_stop()
        fake.pages[stop]["properties"]["Confirmation"] = {"id": "p", "type": "rich_text", "rich_text": rich}
        assert self.book(api, stop) is None
        # Left alone, it does not have to go back: that press has its Undo.
        other = a_stop("Lunch")
        fake.pages[other]["properties"]["Confirmation"] = {"id": "p", "type": "rich_text", "rich_text": rich}
        token = self.book(api, other, "".join(p["plain_text"] for p in rich))
        assert self.undo(api, other, token).status_code == 200
        assert fake.pages[other]["properties"]["Confirmation"]["rich_text"] == rich

    # ── The Confirmation's links and formatting ──

    BOLD = {"bold": True, "italic": False, "strikethrough": False, "underline": False, "code": False, "color": "red"}
    RICH = [
        {"type": "text", "text": {"content": "Asked ", "link": None}, "annotations": BOLD, "plain_text": "Asked ", "href": None},
        {"type": "text", "text": {"content": "here", "link": {"url": "https://example.test/r/1"}}, "annotations": BOLD,
         "plain_text": "here", "href": "https://example.test/r/1"},
        {"type": "text", "text": {"content": " or ", "link": {"url": "/0123456789abcdef0123456789abcdef"}}, "plain_text": " or ",
         "href": "/0123456789abcdef0123456789abcdef"},
        {"type": "mention", "mention": {"type": "user", "user": {"object": "user", "id": "u1", "name": "Robin"}},
         "annotations": BOLD, "plain_text": "@Robin", "href": None},
        {"type": "mention", "mention": {"type": "date", "date": {"start": "2026-10-20", "end": None, "time_zone": None}},
         "plain_text": "2026-10-20", "href": None},
    ]
    WRITABLE = [
        {"type": "text", "text": {"content": "Asked ", "link": None}, "annotations": BOLD},
        {"type": "text", "text": {"content": "here", "link": {"url": "https://example.test/r/1"}}, "annotations": BOLD},
        {"type": "text", "text": {"content": " or ", "link": {"url": "https://www.notion.so/0123456789abcdef0123456789abcdef"}}},
        {"type": "mention", "mention": {"type": "user", "user": {"id": "u1"}}, "annotations": BOLD},
        {"type": "mention", "mention": {"type": "date", "date": {"start": "2026-10-20", "end": None, "time_zone": None}}},
    ]

    def test_links_and_formatting_go_back_too(self, fake, api):
        stop = a_stop()
        fake.pages[stop]["properties"]["Confirmation"] = {"id": "p", "type": "rich_text", "rich_text": self.RICH}
        assert self.undo(api, stop, self.book(api, stop)).status_code == 200
        assert patches(fake)[-1]["properties"]["Confirmation"] == {"rich_text": self.WRITABLE}

    def test_a_confirmation_that_says_the_same_is_not_written(self, fake, api):
        stop = a_stop()
        rich = self.RICH[:2]
        fake.pages[stop]["properties"]["Confirmation"] = {"id": "p", "type": "rich_text", "rich_text": rich}
        token = self.book(api, stop, "Asked here")
        assert "Confirmation" not in patches(fake)[-1]["properties"]
        assert self.undo(api, stop, token).status_code == 200
        assert "Confirmation" not in patches(fake)[-1]["properties"]
        assert fake.pages[stop]["properties"]["Confirmation"]["rich_text"] == rich

    def test_a_link_added_to_the_same_words_since_is_a_change(self, fake, api):
        stop = a_stop()
        token = self.book(api, stop, "here")
        fake.pages[stop]["properties"]["Confirmation"] = {"id": "p", "type": "rich_text", "rich_text": self.RICH[1:2]}
        answer = self.undo(api, stop, token)
        assert answer.status_code == 400 and "changed after it was marked booked" in answer.json()["detail"]


class TestThePartnersUndo:
    """The partner takes back only their own removal or booking (the owner, 2026-12-28); the owner takes back either."""

    @pytest.fixture
    def both(self, fake):
        """The routes as each person: who is asking is set around the request, as the gate does."""
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")

        def asked_by(person):
            async def gate(scope, receive, send):
                token = access.set_viewer(person)
                try:
                    await app(scope, receive, send)
                finally:
                    access.reset_viewer(token)
            return TestClient(gate)

        return asked_by(access.OWNER), asked_by(access.PARTNER)

    @staticmethod
    def restore(who, stop, **more):
        return who.post("/api/trip/stops/{}/restore".format(stop), **more)

    @staticmethod
    def book(who, stop):
        return who.post("/api/trip/stops/{}/booked".format(stop), json={"confirmation": "ABC-1"}).json()["undo"]

    @staticmethod
    def undo(who, stop, token, **more):
        return who.post("/api/trip/stops/{}/booked/undo".format(stop), json={"undo": token}, **more)

    def test_a_stop_they_removed_comes_back(self, fake, both):
        _, partner = both
        stop = a_stop()
        assert partner.delete("/api/trip/stops/" + stop).json() == {"ok": True}
        answer = self.restore(partner, stop)
        assert answer.status_code == 200 and answer.json() == {"ok": True}      # none of the page's other columns
        assert fake.pages[stop]["in_trash"] is False and held(stop)

    def test_a_stop_the_owner_removed_does_not(self, fake, both):
        owner, partner = both
        stop = a_stop()
        owner.delete("/api/trip/stops/" + stop)
        answer = self.restore(partner, stop)
        assert answer.status_code == 400 and answer.json()["detail"] == "only the person who removed this stop can put it back"
        assert fake.pages[stop]["in_trash"] is True and held(stop) is None
        assert self.restore(owner, stop).status_code == 200

    def test_the_owner_takes_back_either(self, fake, both):
        owner, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        assert self.restore(owner, stop).status_code == 200
        token = self.book(partner, stop)
        assert self.undo(owner, stop, token).status_code == 200
        assert columns(fake, stop)["Booking"] == "No booking needed"

    def test_their_removal_counts_once(self, fake, both):
        """Put back, then removed by the owner or in Notion: the earlier removal is not a key to that one."""
        owner, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        assert self.restore(partner, stop).status_code == 200
        fake.pages[stop]["in_trash"] = True
        assert self.restore(partner, stop).status_code == 400
        fake.pages[stop]["in_trash"] = False
        partner.delete("/api/trip/stops/" + stop)
        self.restore(owner, stop)
        owner.delete("/api/trip/stops/" + stop)
        assert self.restore(partner, stop).status_code == 400

    def test_a_stop_already_in_the_trash_was_not_removed_by_them(self, fake, both):
        """In Notion, or by a press whose answer was lost: they are told there is no Undo."""
        _, partner = both
        stop = a_stop()
        fake.pages[stop]["in_trash"] = True
        assert partner.delete("/api/trip/stops/" + stop).json() == {"ok": True, "undo": None}
        assert self.restore(partner, stop).status_code == 400
        assert fake.pages[stop]["in_trash"] is True

    def test_only_what_they_just_removed(self, fake, both, monkeypatch):
        _, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        now = edits.time.time()
        monkeypatch.setattr(edits.time, "time", lambda: now + edits.UNDO_SECONDS + 1)
        assert self.restore(partner, stop).status_code == 400
        assert fake.pages[stop]["in_trash"] is True

    def test_a_booking_of_theirs_is_undone_and_the_owners_is_not(self, fake, both):
        owner, partner = both
        stop, other = a_stop(), a_stop("Lunch")
        answer = self.undo(partner, stop, self.book(partner, stop))
        assert answer.status_code == 200 and answer.json() == {"ok": True}
        assert columns(fake, stop)["Booking"] == "No booking needed"
        token = self.book(owner, other)
        answer = self.undo(partner, other, token)
        assert answer.status_code == 400 and answer.json()["detail"] == "only the person who marked this stop booked can undo it"
        assert columns(fake, other)["Booking"] == "Booked"
        assert self.undo(owner, other, token).status_code == 200

    def test_a_trip_hidden_since_is_a_404(self, fake, both):
        """Made private after they removed one stop and booked another: named or not, neither is there for them."""
        _, partner = both
        gone, stop = a_stop(), a_stop("Lunch")
        partner.delete("/api/trip/stops/" + gone)
        token = self.book(partner, stop)
        conn = trip_db.connect()
        conn.execute("INSERT INTO trips (id, name, created_by) VALUES (?, 'Other', 'me') ON CONFLICT(id) DO NOTHING", (edits.scope.DEFAULT_TRIP_ID,))
        conn.execute("UPDATE trips SET private = 1 WHERE id = ?", (edits.scope.DEFAULT_TRIP_ID,))
        conn.commit()
        conn.close()
        for params in ({}, {"trip": edits.scope.DEFAULT_TRIP_ID}):
            assert self.restore(partner, gone, params=params).status_code == 404
            assert self.undo(partner, stop, token, params=params).status_code == 404
        assert fake.pages[gone]["in_trash"] is True and columns(fake, stop)["Booking"] == "Booked"

    def test_a_stop_changed_in_notion_since_they_removed_it_stays_as_it_is(self, fake, both):
        """Put back there and removed again: the page is in the trash, and its last edit is not theirs."""
        owner, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        fake.pages[stop]["last_edited_time"] = "2026-11-11T12:04:00.000Z"
        answer = self.restore(partner, stop)
        assert answer.status_code == 400 and "changed in Notion after it was removed" in answer.json()["detail"]
        assert fake.pages[stop]["in_trash"] is True and held(stop) is None
        assert self.restore(owner, stop).status_code == 200

    def test_only_a_booking_they_just_made(self, fake, both, monkeypatch):
        owner, partner = both
        stop = a_stop()
        token = self.book(partner, stop)
        now = edits.time.time()
        monkeypatch.setattr(edits.time, "time", lambda: now + edits.UNDO_SECONDS + 1)
        answer = self.undo(partner, stop, token)
        assert answer.status_code == 400 and "no longer be undone" in answer.json()["detail"]
        assert columns(fake, stop)["Booking"] == "Booked"
        assert self.undo(owner, stop, token).status_code == 200          # the owner's has no such limit

    def test_a_press_with_no_time_kept_is_the_owners_to_undo(self, fake, both):
        owner, partner = both
        stop = a_stop()
        token = self.book(partner, stop)
        conn = trip_db.connect()
        kept = json.loads(conn.execute("SELECT value FROM settings WHERE key = 'booked_undo'").fetchone()["value"])
        conn.execute("UPDATE settings SET value = ? WHERE key = 'booked_undo'",
                     (json.dumps([{k: v for k, v in r.items() if k != "at"} for r in kept]),))
        conn.commit()
        conn.close()
        assert self.undo(partner, stop, token).status_code == 400
        assert self.undo(owner, stop, token).status_code == 200

    @pytest.mark.parametrize("trashed", [True, False])
    def test_a_page_moved_to_another_database_is_not_put_back(self, fake, both, trashed):
        _, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        fake.pages[stop].update(parent={"type": "data_source_id", "data_source_id": PLACES}, in_trash=trashed)
        answer = self.restore(partner, stop)
        assert answer.status_code == 400 and "no longer in this trip's itinerary" in answer.json()["detail"]
        assert fake.pages[stop]["in_trash"] is trashed and held(stop) is None

    def test_a_booking_on_a_page_moved_to_another_database_is_left(self, fake, both):
        _, partner = both
        stop = a_stop()
        token = self.book(partner, stop)
        fake.pages[stop]["parent"] = {"type": "data_source_id", "data_source_id": PLACES}
        answer = self.undo(partner, stop, token)
        assert answer.status_code == 400 and "no longer in this trip's itinerary" in answer.json()["detail"]
        assert columns(fake, stop)["Booking"] == "Booked"

    # ── Two people at once: one change to a stop at a time ──

    @staticmethod
    def during_the_read(fake, monkeypatch, press):
        """Run `press` in another thread once the next page has been read and before anything is written."""
        real, threads = fake._call, []

        def call(method, path, what, json=None):
            answer = copy.deepcopy(real(method, path, what, json))       # as it was read, whatever comes next
            if method == "GET" and not threads:
                threads.append(threading.Thread(target=press))
                threads[0].start()
                threads[0].join(0.5)                      # it finishes now, or waits its turn
            return answer

        monkeypatch.setattr(fake, "_call", call)
        return threads

    def test_the_owners_booking_during_their_undo_stands(self, fake, both, monkeypatch):
        owner, partner = both
        stop = a_stop()
        token = self.book(partner, stop)
        threads = self.during_the_read(fake, monkeypatch, lambda: owner.post(
            "/api/trip/stops/{}/booked".format(stop), json={"confirmation": "XYZ-9"}))
        self.undo(partner, stop, token)
        threads[0].join(5)
        assert columns(fake, stop) == {"Booking": "Booked", "Reservation status": "Booked", "Confirmation": "XYZ-9"}
        assert held(stop)["Confirmation"] == "XYZ-9"

    def test_the_owners_removal_during_their_restore_stands(self, fake, both, monkeypatch):
        owner, partner = both
        stop = a_stop()
        partner.delete("/api/trip/stops/" + stop)
        threads = self.during_the_read(fake, monkeypatch, lambda: owner.delete("/api/trip/stops/" + stop))
        self.restore(partner, stop)
        threads[0].join(5)
        assert fake.pages[stop]["in_trash"] is True and held(stop) is None
        assert self.restore(partner, stop).status_code == 400

    def test_a_stop_busy_too_long_is_said_and_others_are_free(self, fake, both, monkeypatch):
        owner, partner = both
        stop, other = a_stop(), a_stop("Lunch")
        monkeypatch.setattr(edits, "STOP_WAIT", 0.01)
        with edits._one_at_a_time(stop):
            answer = owner.delete("/api/trip/stops/" + stop)
            assert answer.status_code == 400 and "being changed" in answer.json()["detail"]
            assert partner.delete("/api/trip/stops/" + other).status_code == 200
        assert owner.delete("/api/trip/stops/" + stop).status_code == 200

    def test_the_calendar_is_updated_after_the_turn_is_over(self, fake, both, monkeypatch):
        _, partner = both
        stop, waiting = a_stop(), []
        monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: waiting.append(dict(edits._STOP_LOCKS)))
        self.undo(partner, stop, self.book(partner, stop))
        partner.delete("/api/trip/stops/" + stop)
        self.restore(partner, stop)
        assert waiting == [{}] * 4
