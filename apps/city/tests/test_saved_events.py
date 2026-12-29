"""Keeping one event.

Everything else this app persists is a whole day — a digest is forty events and
a sentence. "I want to go to this one thing on Thursday" had nowhere to live at
all, so the choice was save the entire list or lose it.

The row carries a *copy* of the event rather than a reference to one, because
there is nothing to refer to: search results are never persisted, deliberately,
and the same show arrives from a different source with a different id every
time. Identity is what the event *is* — title, date, venue — which is the same
triple `_merge_same_bill` already treats as one event.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import city as app


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A fresh saved-events file per test."""
    monkeypatch.setattr(app, "SAVED_DB", str(tmp_path / "saved.db"))
    with TestClient(app.app) as c:
        yield c


AN_EVENT = {
    "title": "Sammy Virji",
    "_event_date": "2026-09-12",
    "venue": "Elsewhere",
    "address": "599 Johnson Ave",
    "url": "https://example.test/e",
    "source": "Dice.fm",
    "category": "Music",
    "price": "$20",
    "time": "8:00 PM",
    "description": "A night",
    "image_url": "https://example.test/i.jpg",
}


def saved(client):
    return client.get("/api/saved").json()["events"]


class TestKeepingOne:
    def test_it_comes_back(self, client):
        assert client.post("/api/saved", json=AN_EVENT).json()["success"] is True
        rows = saved(client)
        assert len(rows) == 1
        assert rows[0]["title"] == "Sammy Virji"
        assert rows[0]["venue"] == "Elsewhere"

    def test_the_card_fields_survive(self, client):
        """A saved event has to render as a card without the search that found
        it, so the fields a card reads are copied rather than referenced."""
        client.post("/api/saved", json=AN_EVENT)
        row = saved(client)[0]
        for field in ("url", "price", "time", "category", "source", "address"):
            assert row[field] == AN_EVENT[field], field
        assert row["description"] == "A night"
        assert row["image_url"] == "https://example.test/i.jpg"

    def test_saving_twice_keeps_one(self, client):
        """The star is a toggle and a double-tap on a phone is one intention."""
        client.post("/api/saved", json=AN_EVENT)
        client.post("/api/saved", json=AN_EVENT)
        assert len(saved(client)) == 1

    def test_the_same_show_from_another_source_is_the_same_event(self, client):
        """Dice and Songkick both list it, with different ids and different
        prices. Identity is title, date and venue."""
        client.post("/api/saved", json=AN_EVENT)
        client.post("/api/saved", json={**AN_EVENT, "source": "Songkick", "price": "£18"})
        assert len(saved(client)) == 1

    def test_a_different_night_is_a_different_event(self, client):
        client.post("/api/saved", json=AN_EVENT)
        client.post("/api/saved", json={**AN_EVENT, "_event_date": "2026-09-13"})
        assert len(saved(client)) == 2

    def test_a_different_venue_is_a_different_event(self, client):
        client.post("/api/saved", json=AN_EVENT)
        client.post("/api/saved", json={**AN_EVENT, "venue": "Bossa Nova"})
        assert len(saved(client)) == 2

    def test_case_and_spacing_do_not_make_a_duplicate(self, client):
        client.post("/api/saved", json=AN_EVENT)
        client.post("/api/saved", json={**AN_EVENT, "title": "  SAMMY   VIRJI "})
        assert len(saved(client)) == 1


class TestWhatItRefuses:
    def test_an_event_with_no_date_cannot_be_saved(self, client):
        """Reddit posts carry none. Saving one under today's date would put a
        thing that may be weeks away into tonight's list."""
        r = client.post("/api/saved", json={"title": "Someone mentioned a show"})
        assert r.status_code == 400
        assert "no date" in r.json()["error"]

    def test_a_malformed_date_is_refused(self, client):
        for bad in ["2026-13-45", "tomorrow", "", "../etc"]:
            r = client.post("/api/saved", json={"title": "X", "_event_date": bad})
            assert r.status_code == 400, bad

    def test_an_event_with_no_title_is_refused(self, client):
        r = client.post("/api/saved", json={"_event_date": "2026-09-12"})
        assert r.status_code == 400

    def test_a_malformed_body_does_not_raise(self, client):
        assert client.post("/api/saved", content=b"not json").status_code == 400
        assert client.post("/api/saved", json=["wrong"]).status_code == 400

    def test_an_enormous_field_is_truncated(self, client):
        client.post("/api/saved", json={**AN_EVENT, "description": "x" * 100000})
        row = saved(client)[0]
        assert len(row.get("description", "")) < 5000


class TestDroppingOne:
    def test_it_goes(self, client):
        key = client.post("/api/saved", json=AN_EVENT).json()["event_key"]
        assert client.delete(f"/api/saved/{key}").json()["removed"] == 1
        assert saved(client) == []

    def test_undo_keeps_it_again_as_it_was(self, client):
        """The screen's Undo posts the row the list gave it."""
        client.post("/api/saved", json={**AN_EVENT, "event_status": "moved"})
        before = saved(client)[0]
        client.delete("/api/saved/" + before["event_key"])
        assert saved(client) == []
        client.post("/api/saved", json=before)
        after = saved(client)[0]
        for row in (before, after):
            row.pop("saved_id"), row.pop("saved_at")
        assert after == before
        assert after["event_status"] == "moved"

    def test_removing_something_that_is_not_there_is_not_an_error(self, client):
        r = client.delete("/api/saved/nothing-by-this-key")
        assert r.status_code == 200
        assert r.json()["removed"] == 0

    def test_the_key_the_card_holds_is_the_key_that_deletes(self, client):
        """The list has to be un-saveable without a round trip through the id
        the database happened to assign."""
        client.post("/api/saved", json=AN_EVENT)
        key = saved(client)[0]["event_key"]
        assert client.delete(f"/api/saved/{key}").json()["removed"] == 1


class TestTheOrder:
    def test_upcoming_events_come_first_in_date_order(self, client):
        for day in ("2031-09-14", "2031-09-12", "2031-09-13"):
            client.post("/api/saved", json={**AN_EVENT, "_event_date": day,
                                            "title": "Show " + day})
        dates = [e["_event_date"] for e in saved(client)]
        assert dates == ["2031-09-12", "2031-09-13", "2031-09-14"]

    def test_past_events_sort_behind_rather_than_disappearing(self, client, monkeypatch):
        """A night you went to still answers "what was that place called" for a
        while. It just should not sit above Friday."""
        import datetime as dt

        monkeypatch.setattr(app, "_today", lambda: dt.date(2031, 9, 13))
        client.post("/api/saved", json={**AN_EVENT, "_event_date": "2031-09-01",
                                        "title": "Last week"})
        client.post("/api/saved", json={**AN_EVENT, "_event_date": "2031-09-20",
                                        "title": "Next week"})
        rows = saved(client)
        assert [r["title"] for r in rows] == ["Next week", "Last week"]
        assert rows[1]["past"] is True


class TestItCannotTakeTheAppDown:
    def test_an_unwritable_database_degrades_rather_than_500s(self, client, monkeypatch):
        """Saving is a convenience. Losing it must not lose the search."""
        monkeypatch.setattr(app, "_saved_conn", lambda: None)
        listed = client.get("/api/saved")
        assert listed.status_code == 200
        assert listed.json()["events"] == []
        assert client.post("/api/saved", json=AN_EVENT).status_code == 503


class TestTheKeyTheClientUses:
    """The browser must never derive this itself.

    It is a sha1 of a normalized title, date and venue. A second implementation
    in JavaScript would fail by silently never matching — which looks exactly
    like "saving is broken" and is far harder to see than an error. So the
    server stamps it on search results and on saved rows, and the two have to be
    the same value.
    """

    def test_a_search_result_carries_one(self, monkeypatch):
        import asyncio

        for name in ("_fetch_eventbrite", "_fetch_nyc_parks", "_fetch_nyc_parks_programs",
                     "_fetch_ra", "_fetch_luma", "_fetch_meetup",
                     "_fetch_donyc", "_fetch_dice", "_fetch_songkick",
                     "_fetch_ticketmaster", "_fetch_skint"):
            async def one(*a, _n=name, **k):
                if _n != "_fetch_dice":
                    return []
                return [{
                    "title": "Sammy Virji", "_event_date": "2026-09-12",
                    "venue": "Elsewhere", "source": "Dice.fm", "category": "Music",
                    "zip_code": "11222", "date": "2026-09-12",
                }]
            monkeypatch.setattr(app, name, one)
        monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)
        app._cache.clear()

        out = asyncio.run(app.search_events_free("greenpoint", "2026-09-12"))
        events = out["data"]["events"]
        assert events, "the stub produced nothing to check"
        assert all(e.get("event_key") for e in events)

    def test_it_matches_what_saving_produces(self, client):
        """The whole contract: the key on the card is the key in the database."""
        stamped = app._event_key("Sammy Virji", "2026-09-12", "Elsewhere")
        returned = client.post("/api/saved", json=AN_EVENT).json()["event_key"]
        assert returned == stamped
        assert saved(client)[0]["event_key"] == stamped


# ── One owner, however he came in (Nov 15 review) ────────────────────────────

HER = "her@example.com"


@pytest.fixture
def as_her():
    from core import access as coreaccess
    marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email(HER))
    yield
    coreaccess.reset_viewer_email(marks[1])
    coreaccess.reset_viewer(marks[0])


def _row(user_key, title="Sammy Virji"):
    import sqlite3
    conn = sqlite3.connect(app.SAVED_DB)
    key = app._event_key(title, AN_EVENT["_event_date"], AN_EVENT["venue"])
    conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, "
                 "saved_at) VALUES (?,?,?,?,?,?)",
                 (user_key, key, AN_EVENT["_event_date"], title, AN_EVENT["venue"], 1.0))
    conn.commit()
    conn.close()
    return key


class TestHisSavesAreOneListWhicheverWayHeCameIn:
    """Saved through the tunnel (u_<hash>), read on the tailnet (no key): Home
    and the reminder saw it, the Saved strip did not, and Unsave removed 0 rows
    while answering success."""

    def test_a_save_made_through_the_tunnel_is_listed_on_the_tailnet(self, client):
        saved(client)                       # creates the table
        _row("u_0123456789abcdef")
        assert [e["title"] for e in saved(client)] == ["Sammy Virji"]

    def test_unsave_on_the_tailnet_removes_the_tunnel_row(self, client):
        saved(client)
        key = _row("u_0123456789abcdef")
        assert client.delete("/api/saved/" + key).json()["removed"] == 1
        assert saved(client) == []

    def test_starring_again_on_the_other_path_does_not_make_a_second_row(self, client):
        saved(client)
        _row("u_0123456789abcdef")
        client.post("/api/saved", json=AN_EVENT)
        import sqlite3
        conn = sqlite3.connect(app.SAVED_DB)
        assert conn.execute("SELECT COUNT(*) FROM saved_events").fetchone()[0] == 1
        conn.close()

    def test_two_old_rows_for_one_event_list_once(self, client):
        saved(client)
        _row("u_0123456789abcdef")
        _row("a_0123456789abcdef")
        assert len(saved(client)) == 1

    def test_hers_stay_hers_and_his_stay_out_of_her_list(self, client, monkeypatch, as_her):
        monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", HER)
        saved(client)
        _row("")                                          # his
        assert saved(client) == []
        client.post("/api/saved", json={**AN_EVENT, "title": "Her show"})
        assert [e["title"] for e in saved(client)] == ["Her show"]
        his_key = app._event_key("Sammy Virji", AN_EVENT["_event_date"], AN_EVENT["venue"])
        assert client.delete("/api/saved/" + his_key).json()["removed"] == 0
