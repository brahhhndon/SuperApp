"""Sold out, cancelled and moved are three different things.

Until 2026-11-06 they were one: Ticketmaster's `offsale`, `cancelled` and
`postponed` all became `tickets_sold_out`, and so did Eventbrite's
`is_cancelled`. A show the venue had cancelled was starred, saved and shown as
merely sold out — the one status that says "it is still happening, you just
can't get in" (docs/specs/smart-states.md, §2.3).

Nothing here asks a source again: a saved event keeps the status it was saved
with (NYC Today waits to be asked, Nov 6).
"""

from __future__ import annotations

import asyncio
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

import city as app
import event_facts
import ranking


class TestTheWords:
    @pytest.mark.parametrize("word, status", [
        ("onsale", None),
        ("offsale", "sold_out"),
        ("cancelled", "cancelled"),
        ("canceled", "cancelled"),
        ("postponed", "moved"),
        ("rescheduled", "moved"),
        ("https://schema.org/EventScheduled", None),
        ("https://schema.org/EventCancelled", "cancelled"),
        ("https://schema.org/EventPostponed", "moved"),
        ("https://schema.org/EventRescheduled", "moved"),
        ("https://schema.org/EventMovedOnline", "moved"),
        ("", None),
        (None, None),
    ])
    def test_a_sources_word_reads_as_one_status(self, word, status):
        assert event_facts._status_from_word(word) == status

    def test_an_event_reads_its_own_status_before_the_ticket_flag(self):
        assert event_facts.event_status({"event_status": "cancelled", "tickets_sold_out": True}) == "cancelled"
        assert event_facts.event_status({"tickets_sold_out": True}) == "sold_out"
        assert event_facts.event_status({"tickets_sold_out": None}) is None
        assert event_facts.event_status({"event_status": "made up"}) is None


def _tm_event(name, code):
    return {
        "name": name,
        "url": "https://ticketmaster.test/" + name,
        "dates": {"start": {"localDate": "2026-11-20", "localTime": "20:00:00"},
                  "status": {"code": code}},
        "_embedded": {"venues": [{"name": "Brooklyn Steel", "postalCode": "11211",
                                  "address": {"line1": "319 Frost St"},
                                  "city": {"name": "Brooklyn"}}]},
    }


class TestTicketmaster:
    def test_cancelled_and_postponed_are_not_sold_out(self, monkeypatch):
        body = {"_embedded": {"events": [
            _tm_event("On", "onsale"), _tm_event("Gone", "offsale"),
            _tm_event("Off", "cancelled"), _tm_event("Later", "postponed"),
        ]}}

        async def get(url, **kwargs):
            return httpx.Response(200, json=body, request=httpx.Request("GET", url))

        monkeypatch.setattr(app._http, "get", get)
        events = {e["title"]: e for e in asyncio.run(app._fetch_ticketmaster("k", "2026-11-20"))}
        assert {t: (e["tickets_sold_out"], e["event_status"]) for t, e in events.items()} == {
            "On": (False, None),
            "Gone": (True, "sold_out"),
            "Off": (False, "cancelled"),
            "Later": (False, "moved"),
        }


def ev(**kw):
    base = {"title": "Metric", "venue": "", "address": "", "time": "", "description": "",
            "url": "", "image_url": "", "price": "Unknown", "source": "test",
            "_event_date": "2026-09-05"}
    base.update(kw)
    return base


class TestMerging:
    def test_a_cancellation_from_either_listing_stands(self):
        rich = ev(image_url="x", url="u", tickets_sold_out=True, event_status="sold_out")
        thin = ev(event_status="cancelled")
        merged = ranking._dedupe_events([rich, thin])[0]
        assert event_facts.event_status(merged) == "cancelled"

    def test_a_lesser_word_does_not_overwrite_a_graver_one(self):
        rich = ev(image_url="x", url="u", event_status="moved")
        thin = ev(tickets_sold_out=True, event_status="sold_out")
        assert ranking._dedupe_events([rich, thin])[0]["event_status"] == "moved"


AN_EVENT = {"title": "Japanese Breakfast", "_event_date": "2026-11-20", "venue": "Brooklyn Steel",
            "url": "https://ticketmaster.test/jb", "source": "Ticketmaster", "time": "8:00pm"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "SAVED_DB", str(tmp_path / "saved.db"))
    with TestClient(app.app) as c:
        yield c


def saved(client):
    return client.get("/api/saved").json()["events"]


class TestSaving:
    @pytest.mark.parametrize("status", ["sold_out", "cancelled", "moved"])
    def test_each_status_is_kept_as_itself(self, client, status):
        client.post("/api/saved", json={**AN_EVENT, "event_status": status,
                                         "tickets_sold_out": status == "sold_out"})
        row = saved(client)[0]
        assert row["event_status"] == status
        conn = sqlite3.connect(app.SAVED_DB)
        assert conn.execute("SELECT status FROM saved_events").fetchone()[0] == status
        conn.close()

    def test_an_ordinary_event_has_no_status(self, client):
        client.post("/api/saved", json=AN_EVENT)
        assert saved(client)[0]["event_status"] is None

    def test_an_unknown_status_is_not_stored(self, client):
        client.post("/api/saved", json={**AN_EVENT, "event_status": "<b>gone</b>"})
        assert saved(client)[0]["event_status"] is None

    def test_a_file_from_before_gains_the_column_and_keeps_its_rows(self, client):
        """The file on the server was made without `status`. Its rows were
        saved with `tickets_sold_out` alone, which is all they can say."""
        conn = sqlite3.connect(app.SAVED_DB)
        conn.execute("DROP TABLE IF EXISTS saved_events")
        conn.execute("""CREATE TABLE saved_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL, event_key TEXT NOT NULL,
            event_date TEXT NOT NULL, title TEXT NOT NULL, venue TEXT, address TEXT, url TEXT,
            source TEXT, category TEXT, price TEXT, time TEXT, payload TEXT, saved_at REAL NOT NULL)""")
        conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, payload, saved_at) "
                     "VALUES ('', 'old1', '2026-11-20', 'Old sold out', '{\"tickets_sold_out\": true}', 1)")
        conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, payload, saved_at) "
                     "VALUES ('', 'old2', '2026-11-21', 'Old ordinary', '{}', 2)")
        conn.commit()
        conn.close()

        rows = {r["title"]: r for r in saved(client)}
        assert rows["Old sold out"]["event_status"] == "sold_out"
        assert rows["Old ordinary"]["event_status"] is None
        client.post("/api/saved", json={**AN_EVENT, "event_status": "cancelled"})
        assert {r["title"]: r["event_status"] for r in saved(client)}["Japanese Breakfast"] == "cancelled"


def test_two_first_connections_at_once_both_get_a_connection(tmp_path, monkeypatch):
    """An old file and two requests together: both read the column as
    missing, one adds it, and the other must not come back None (which the
    saved strip shows as "saving is unavailable")."""
    path = tmp_path / "saved.db"
    monkeypatch.setattr(app, "SAVED_DB", str(path))
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE saved_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL, event_key TEXT NOT NULL,
        event_date TEXT NOT NULL, title TEXT NOT NULL, venue TEXT, address TEXT, url TEXT,
        source TEXT, category TEXT, price TEXT, time TEXT, payload TEXT, saved_at REAL NOT NULL)""")
    conn.commit()
    conn.close()

    # The race, made certain: PRAGMA says "no status", and by the time this
    # connection runs its ALTER another one already has.
    real_connect = sqlite3.connect

    class Late:
        def __init__(self, inner):
            self.inner = inner

        def execute(self, sql, *args):
            if sql.startswith("ALTER TABLE saved_events ADD COLUMN status"):
                other = real_connect(path)
                other.execute(sql)
                other.commit()
                other.close()
            return self.inner.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    monkeypatch.setattr(app.sqlite3, "connect", lambda *a, **k: Late(real_connect(*a, **k)))
    got = app._saved_conn()
    assert got is not None
    got.close()
