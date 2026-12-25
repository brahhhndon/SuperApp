"""Follows: an artist or a venue, and the shows they announce (follows.py).

The matching is deterministic (no model), so its edges are pinned here; the
nightly look is run with the sources replaced, and Lidarr with a fake HTTP
`get` shaped like Lidarr's own `GET /api/v1/artist` answer.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

import backups
import city
import follows as fl
from core import access as coreaccess
from core import push

TODAY = date(2026, 11, 14)
HER = "jordan@example.test"


def show(title, day="2027-02-12", venue="Brooklyn Steel", **over):
    ev = {"title": title, "_event_date": day, "venue": venue, "time": "8:00pm",
          "url": "https://example.test/" + title.replace(" ", "-"), "source": "Dice.fm"}
    ev.update(over)
    return ev


# ── Names ────────────────────────────────────────────────────────────────────


class TestNames:
    @pytest.mark.parametrize("raw,key", [
        ("The National", "national"),
        ("Beyoncé", "beyonce"),
        ("Sigur Rós", "sigur ros"),
        ("Mø", "mo"),
        ("Guns N' Roses", "guns n roses"),
        ("Simon & Garfunkel", "simon and garfunkel"),
        ("Fred again.. feat. Skrillex", "fred again"),
        ("  KAYTRANADA!! ", "kaytranada"),
        ("AC/DC", "ac dc"),
        ("...", ""),
    ])
    def test_match_key(self, raw, key):
        assert fl.match_key(raw) == key

    @pytest.mark.parametrize("artist,fields,hit", [
        ("Caribou", ["Caribou: Honey Tour"], True),
        ("Bonobo", ["Bonobo (DJ Set)"], True),
        ("Arca", ["Arca live"], True),
        ("Four Tet", ["Four Tet b2b Floating Points"], True),
        ("Floating Points", ["Four Tet b2b Floating Points"], True),
        ("The National", ["The National with Phoebe Bridgers"], True),
        ("Phoebe Bridgers", ["The National w/ Phoebe Bridgers"], True),
        ("Beyoncé", ["BEYONCE - Renaissance"], True),
        ("Sammy Virji", ["Night of bass", "Sammy Virji"], True),          # a line-up entry
        ("Simon & Garfunkel", ["Simon and Garfunkel live"], True),
        ("Florence + The Machine", ["Florence and the Machine"], True),
        ("Bicep", ["Bicep Live in Brooklyn"], True),
        ("Bonobo", ["Bonobo at Brooklyn Steel"], True),
        ("Khruangbin", ["Khruangbin Tour 2027"], True),
        ("Jimi Hendrix Experience", ["The Jimi Hendrix Experience"], True),
        ("Björk", ["BJORK"], True),
        ("Jay-Z", ["JAY Z"], True),
        # A tribute is somebody else (asserted True before 2026-11-15: a
        # Simon & Garfunkel follow was told about a tribute night).
        ("Simon & Garfunkel", ["Simon and Garfunkel tribute night"], False),
        ("Taylor Swift", ["The Music of Taylor Swift & More For Kids"], False),
        ("Big Thief", ["Big Thief Tribute Night"], False),
        ("Prince", ["A Tribute to Prince"], False),
        ("Pink Floyd", ["The Pink Floyd Experience"], False),
        ("Taylor Swift", ["Taylor Swift Night"], False),
        ("Phish", ["Phish covers band"], False),
        ("Fleetwood Mac", ["Rumours: a salute to Fleetwood Mac"], False),
        ("Air", ["Air Supply live"], False),
        ("Fred again.. feat. Skrillex", ["Fred again.. at Brooklyn Mirage"], True),
        # One-word names must be a whole act, not a word in a title.
        ("Air", ["Open Air Cinema"], False),
        ("The National", ["Jazz at National Sawdust"], False),
        ("Caribou", ["Caribou Coffee pop-up"], False),
        ("Four Tet", ["Fourteen tet"], False),
        ("Arca", [None, ""], False),
        # Theme nights and tributes in the wordings Dice and Do NYC use
        # (Nov 15 review: each of these was True).
        ("Taylor Swift", ["Taylor Swift Eras Dance Party"], False),
        ("Taylor Swift", ["Swiftie Night: Taylor Swift vs Olivia Rodrigo"], False),
        ("Drake", ["Drake vs. Kendrick: The Party"], False),
        ("Queen", ["Queen: A Night at the Opera performed by Killer Queen"], False),
        ("Fleetwood Mac", ["Rumours: The Fleetwood Mac Show"], False),
        ("Grateful Dead", ["Dead & Co afterparty: Grateful Dead covers"], False),
        ("Air", ["Wine and Air"], False),
        ("Low", ["High and Low: A Comedy Show"], False),
        # Still the act.
        ("Four Tet", ["Four Tet album release party"], True),
        ("Four Tet", ["Four Tet at Elsewhere: Halloween Party"], True),
        ("Caribou", ["Caribou, Four Tet"], True),
    ])
    def test_artist_in(self, artist, fields, hit):
        assert fl.artist_in(fl.match_key(artist), fields) is hit

    @pytest.mark.parametrize("venue,event_venue,hit", [
        ("Elsewhere", "Elsewhere", True),
        ("Elsewhere", "Elsewhere - Rooftop", True),
        ("The Bell House", "Bell House", True),
        ("Brooklyn Steel", "brooklyn steel", True),
        ("Public Records", "Public  Records, Brooklyn", True),
        ("Elsewhere", "Somewhere Elsewhere", False),
        ("Brooklyn Steel", "Brooklyn Bowl", False),
        ("Brooklyn Steel", "", False),
    ])
    def test_venue_is(self, venue, event_venue, hit):
        assert fl.venue_is(fl.match_key(venue), event_venue) is hit

    def test_phrases(self):
        artist = {"kind": "artist", "name": "Caribou", "title": "Caribou: Honey Tour",
                  "venue": "Brooklyn Steel", "event_date": "2027-02-12"}
        venue = {"kind": "venue", "name": "Elsewhere", "title": "Sammy Virji",
                 "venue": "Elsewhere Rooftop", "event_date": "2027-03-01"}
        assert fl.phrase(artist) == "New: Caribou announced at Brooklyn Steel, Feb 12"
        assert fl.phrase(venue) == "New: Sammy Virji announced at Elsewhere Rooftop, Mar 1"
        title, body = fl.push_words([artist])
        assert title == "New: Caribou announced at Brooklyn Steel, Feb 12"
        title, body = fl.push_words([artist, venue])
        assert title == "2 new shows from who you follow"
        assert body.split("\n") == ["Caribou announced at Brooklyn Steel, Feb 12",
                                    "Sammy Virji announced at Elsewhere Rooftop, Mar 1"]


# ── The routes ───────────────────────────────────────────────────────────────


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(city, "SAVED_DB", str(tmp_path / "saved.db"))
    monkeypatch.setattr(city, "_today", lambda: TODAY)
    monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", HER)
    monkeypatch.delenv("LIDARR_URL", raising=False)
    monkeypatch.delenv("LIDARR_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def client(db):
    with TestClient(city.app) as c:
        yield c


@pytest.fixture
def as_her():
    """The gate's verdict for one of her requests (core/access.py sets these)."""
    marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email(HER))
    yield
    coreaccess.reset_viewer_email(marks[1])
    coreaccess.reset_viewer(marks[0])


class TestRoutes:
    def test_follow_list_and_unfollow(self, client):
        r = client.post("/api/follows", json={"kind": "artist", "name": "Caribou"})
        assert r.status_code == 200 and r.json()["created"] is True
        again = client.post("/api/follows", json={"kind": "artist", "name": "  caribou "})
        assert again.json()["created"] is False                       # the same follow
        client.post("/api/follows", json={"kind": "venue", "name": "Elsewhere"})
        body = client.get("/api/follows").json()
        assert [(f["kind"], f["name"]) for f in body["follows"]] == [("artist", "Caribou"), ("venue", "Elsewhere")]
        assert body["lidarr"] == {"configured": False}
        gone = client.delete("/api/follows/{}".format(r.json()["follow"]["id"]))
        assert gone.json()["removed"] == 1
        assert [f["name"] for f in client.get("/api/follows").json()["follows"]] == ["Elsewhere"]

    @pytest.mark.parametrize("payload", [{"kind": "band", "name": "X"}, {"kind": "artist", "name": "!!"}, {}])
    def test_refuses_what_cannot_be_followed(self, client, payload):
        r = client.post("/api/follows", json=payload)
        assert r.status_code == 400 and r.json()["error"]

    def test_the_event_followed_from_is_known_not_news(self, client):
        ev = show("Caribou: Honey Tour")
        client.post("/api/follows", json={"kind": "artist", "name": "Caribou", "event": ev})
        shows = client.get("/api/follows").json()["shows"]
        assert [(s["title"], s["new"]) for s in shows] == [("Caribou: Honey Tour", False)]
        assert shows[0]["said"] == "New: Caribou announced at Brooklyn Steel, Feb 12"

    def test_hers_are_hers(self, client, as_her):
        client.post("/api/follows", json={"kind": "artist", "name": "Mitski"})
        mine = client.get("/api/follows").json()
        assert [f["name"] for f in mine["follows"]] == ["Mitski"]
        assert "lidarr" not in mine                                  # his library is never offered her

    def test_his_list_leaves_hers_out_and_she_cannot_remove_his(self, db, client):
        his = client.post("/api/follows", json={"kind": "artist", "name": "Caribou"}).json()["follow"]
        marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email(HER))
        try:
            client.post("/api/follows", json={"kind": "artist", "name": "Mitski"})
            assert client.delete("/api/follows/{}".format(his["id"])).json()["removed"] == 0
        finally:
            coreaccess.reset_viewer_email(marks[1])
            coreaccess.reset_viewer(marks[0])
        assert [f["name"] for f in client.get("/api/follows").json()["follows"]] == ["Caribou"]


# ── Finding news ─────────────────────────────────────────────────────────────


def follow(name, kind="artist", user="u_owner"):
    conn = city._follows_conn()
    try:
        return fl.add(conn, user, kind, name)[0]
    finally:
        conn.close()


def nightly(monkeypatch, events):
    async def fake(days=None):
        return {"events": list(events), "asked": 5, "errors": {}}
    monkeypatch.setattr(city, "harvest_for_follows", fake)
    return city.run_follows(today=TODAY)


def end_baselines(start=None, days=800):
    """What a full rotation of nightly looks does, without the rotation: every
    date from `start` on has been seen for every follow (rewritten Nov 15 for
    the per-date baseline)."""
    start = start or TODAY
    conn = city._follows_conn()
    try:
        fl.note_asked(conn, [f["id"] for f in fl.list_follows(conn, "", [])],
                      [date.fromordinal(start.toordinal() + k).isoformat() for k in range(days)])
    finally:
        conn.close()


def listed(catalog, errors=None):
    """A harvest that answers, for the dates asked, what is on sale for them."""
    async def fake(days=None):
        days = list(days) if days is not None else city.follow_days()
        return {"events": [dict(ev) for ev in catalog if ev["_event_date"] in days],
                "asked": len(days), "errors": dict(errors or {})}
    return fake


def nights(monkeypatch, catalog, start, count, errors=None):
    """Run the nightly look `count` nights from `start`; each night's result."""
    monkeypatch.setattr(city, "harvest_for_follows", listed(catalog, errors))
    out = []
    for n in range(count):
        day = date.fromordinal(start.toordinal() + n)
        monkeypatch.setattr(city, "_today", lambda day=day: day)
        out.append(city.run_follows(today=day))
    return out


class TestNews:
    def test_the_first_look_is_a_baseline_and_the_next_finds_news(self, db, monkeypatch):
        """Rewritten 2026-11-15: this ended the baseline after the first night's
        slice, so the shows already on sale on the other dates were news."""
        follow("Caribou")
        follow("Elsewhere", kind="venue")
        first = nightly(monkeypatch, [show("Caribou"), show("Loft party", venue="Elsewhere")])
        assert first["news"] == [] and first["follows"] == 2
        end_baselines()
        second = nightly(monkeypatch, [
            show("Caribou"),                                   # known
            show("Caribou: Honey Tour", source="Songkick"),     # the same show, another source
            show("Caribou", day="2027-04-02", venue="Kings Theatre"),
            show("Sammy Virji", day="2027-03-01", venue="Elsewhere Rooftop"),
            show("Someone else", venue="Bowery Ballroom"),
        ])
        assert sorted(fl.phrase(n) for n in second["news"]) == [
            "New: Caribou announced at Kings Theatre, Apr 2",
            "New: Sammy Virji announced at Elsewhere Rooftop, Mar 1",
        ]
        assert nightly(monkeypatch, [show("Caribou", day="2027-04-02", venue="Kings Theatre")])["news"] == []

    def test_a_search_records_quietly_before_the_baseline_and_as_news_after(self, db, monkeypatch):
        follow("Caribou")
        city._match_follows([show("Caribou")])
        nightly(monkeypatch, [])
        end_baselines()
        city._match_follows([show("Caribou", day="2027-05-05", venue="Elsewhere")])
        conn = city._follows_conn()
        try:
            news = fl.news_for_day(conn, TODAY, "", [])
        finally:
            conn.close()
        assert [n["venue"] for n in news] == ["Elsewhere"]

    def test_the_days_news_is_only_for_the_person_whose_follow_it_is(self, db, monkeypatch):
        follow("Caribou")
        follow("Sammy Virji", user="u_partner")
        nightly(monkeypatch, [])
        end_baselines()
        nightly(monkeypatch, [show("Caribou", day="2027-04-02"), show("Sammy Virji", day="2027-03-01")])
        conn = city._follows_conn()
        try:
            mine, hers = (fl.news_for_day(conn, TODAY, " AND user_key = ?", [u]) for u in ("u_owner", "u_partner"))
        finally:
            conn.close()
        assert ["Caribou" in fl.phrase(n) for n in mine] == [True]
        assert ["Sammy Virji" in fl.phrase(n) for n in hers] == [True]

    def test_past_shows_are_not_news(self, db, monkeypatch):
        follow("Caribou")
        end_baselines()
        assert nightly(monkeypatch, [show("Caribou", day="2026-11-01")])["news"] == []

    def test_nobody_following_asks_no_source(self, db, monkeypatch):
        def boom(days=None):
            raise AssertionError("asked the sources with nobody following")
        monkeypatch.setattr(city, "harvest_for_follows", boom)
        assert city.run_follows(today=TODAY)["asked"] == 0

    def test_news_for_the_brief_is_this_morning_s_or_yesterday_s(self, db):
        f = follow("Caribou")
        end_baselines()
        conn = city._follows_conn()
        try:
            fl.record(conn, [(f, show("Caribou", day="2027-01-10"))], date(2026, 11, 12))
            fl.record(conn, [(f, show("Caribou", day="2027-01-11"))], date(2026, 11, 13))
            fl.record(conn, [(f, show("Caribou", day="2027-01-12"))], TODAY)
            days = [n["event_date"] for n in fl.news_for_day(conn, TODAY, "", [])]
        finally:
            conn.close()
        assert days == ["2027-01-11", "2027-01-12"]


class TestTheHarvest:
    def test_asks_only_the_music_sources_for_each_date(self, db, monkeypatch):
        asked = []

        def fetcher(label):
            async def run(day, _weekend=False):
                asked.append((label, day))
                return [{"title": label + " show", "venue": "V", "time": "20:00"}]
            return run

        labels = ["Eventbrite", "NYC Parks", "Resident Advisor", "Dice.fm", "Do NYC", "Songkick", "Ticketmaster"]
        monkeypatch.setattr(city, "_source_jobs", lambda day, w, n="", tm="": [
            (label, fetcher(label), (day, w)) for label in labels])
        monkeypatch.setattr(city, "_ticketmaster_key", lambda: "")
        got = asyncio.run(city.harvest_for_follows(["2027-01-02", "2027-01-03"]))
        assert sorted({label for label, _ in asked}) == ["Dice.fm", "Do NYC", "Resident Advisor", "Songkick"]
        assert got["asked"] == 8 and len(got["events"]) == 8
        ev = got["events"][0]
        assert ev["_event_date"] == "2027-01-02" and ev["time"] == "8:00pm" and ev["event_key"]

    def test_the_nightly_slice_covers_the_window_in_a_week(self, monkeypatch):
        monkeypatch.setattr(city, "FOLLOWS_WINDOW_DAYS", 56)
        monkeypatch.setattr(city, "FOLLOWS_DAYS_PER_NIGHT", 8)
        seen = set()
        for n in range(7):
            day = date.fromordinal(TODAY.toordinal() + n)
            slice_ = city.follow_days(day)
            assert len(slice_) == 8
            seen |= {(date.fromisoformat(d) - TODAY).days for d in slice_}
        # Each night's dates are relative to that night, so a week covers every
        # offset from tonight's point of view within a day or so of drift.
        assert len(seen) >= 50


# ── The job ──────────────────────────────────────────────────────────────────


class TestTheJob:
    @pytest.fixture
    def pushes(self, db, monkeypatch):
        sent = []
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append((title, body, kw)) or {"sent": 1})
        return sent

    def test_one_push_to_each_person_for_their_own_news(self, pushes, monkeypatch):
        follow("Caribou")
        follow("Mitski", user=city.access_gate.user_key_for_email(HER))
        end_baselines()
        events = [show("Caribou", day="2027-04-02"), show("Mitski", day="2027-05-01", venue="Kings Theatre")]

        async def fake(days=None):
            return {"events": events, "asked": 5, "errors": {"Do NYC 2027-01-01": "boom"}}
        monkeypatch.setattr(city, "harvest_for_follows", fake)
        said = backups.run_follows_job()
        assert "asked 5 (1 failed)" in said and "owner: sent" in said and "partner: sent" in said
        by_person = {kw["person"]: (title, kw) for title, _body, kw in pushes}
        assert by_person["owner"][0] == "New: Caribou announced at Brooklyn Steel, Apr 2"
        assert by_person["partner"][0] == "New: Mitski announced at Kings Theatre, May 1"
        assert all(kw["kind"] == "follows" and kw["url"].startswith("/city") for _t, kw in by_person.values())
        pushes.clear()
        backups.run_follows_job()
        assert pushes == []                                    # each is pushed once

    def test_a_push_that_failed_is_tried_again(self, pushes, monkeypatch):
        follow("Caribou")
        end_baselines()
        monkeypatch.setattr(push, "send", lambda *a, **k: {"sent": 0, "failed": 1})

        async def fake(days=None):
            return {"events": [show("Caribou", day="2027-04-02")], "asked": 5, "errors": {}}
        monkeypatch.setattr(city, "harvest_for_follows", fake)
        assert "did not go" in backups.run_follows_job()
        monkeypatch.setattr(push, "send", lambda title, body, **kw: pushes.append(title) or {"sent": 1})
        backups.run_follows_job()
        assert pushes == ["New: Caribou announced at Brooklyn Steel, Apr 2"]

    def test_every_source_failing_is_a_failed_run(self, pushes, monkeypatch):
        follow("Caribou")

        async def fake(days=None):
            return {"events": [], "asked": 2, "errors": {"a": "x", "b": "y"}}
        monkeypatch.setattr(city, "harvest_for_follows", fake)
        with pytest.raises(RuntimeError):
            backups.run_follows_job()

    def test_quiet_with_nobody_following(self, pushes):
        assert backups.run_follows_job() == "nobody follows anyone yet"


# ── Lidarr ───────────────────────────────────────────────────────────────────


def lidarr_get(status=200, body=None, seen=None):
    async def get(url, headers=None, timeout=None):
        if seen is not None:
            seen.append((url, headers))
        return httpx.Response(status, json=body if body is not None else [],
                              request=httpx.Request("GET", url))
    return get


LIBRARY = [{"artistName": "Caribou", "foreignArtistId": "a", "monitored": True},
           {"artistName": "Sigur Rós", "foreignArtistId": "b", "monitored": False},
           {"artistName": "caribou", "foreignArtistId": "c"}, {"artistName": ""}, "junk"]
ENV = {"LIDARR_URL": "http://192.0.2.5:8686/", "LIDARR_API_KEY": "k" * 32}


class TestLidarr:
    def test_reads_the_library_with_the_key_in_the_header(self):
        seen = []
        names = asyncio.run(fl.lidarr_artists(lidarr_get(body=LIBRARY, seen=seen), env=ENV))
        assert names == ["Caribou", "Sigur Rós"]
        assert seen == [("http://192.0.2.5:8686/api/v1/artist", {"X-Api-Key": "k" * 32, "Accept": "application/json"})]

    @pytest.mark.parametrize("status,body,said", [
        (401, None, "refused the API key"), (500, None, "answered 500"), (200, {"a": 1}, "not a list"),
    ])
    def test_says_what_went_wrong(self, status, body, said):
        with pytest.raises(LookupError, match=said):
            asyncio.run(fl.lidarr_artists(lidarr_get(status, body), env=ENV))

    def test_off_when_unset(self):
        assert fl.lidarr_configured({}) is False
        assert fl.lidarr_configured({"LIDARR_URL": "http://x"}) is False
        assert fl.lidarr_configured(ENV) is True

    def test_import_then_undo(self, client, monkeypatch):
        for k, v in ENV.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(city._http, "get", lidarr_get(body=LIBRARY))
        client.post("/api/follows", json={"kind": "artist", "name": "Caribou"})
        r = client.post("/api/follows/lidarr").json()
        assert r["artists"] == 2 and len(r["added"]) == 1
        assert r["said"] == "Following 1 new artist from Lidarr (2 in its library)"
        body = client.get("/api/follows").json()
        assert body["lidarr"] == {"configured": True}
        assert sorted((f["name"], f["origin"]) for f in body["follows"]) == [("Caribou", "app"), ("Sigur Rós", "lidarr")]
        client.post("/api/follows/lidarr/undo", json={"ids": r["added"]})
        assert [f["name"] for f in client.get("/api/follows").json()["follows"]] == ["Caribou"]

    def test_import_unset_says_so(self, client):
        r = client.post("/api/follows/lidarr")
        assert r.status_code == 400 and "LIDARR_URL" in r.json()["error"]


# ── The baseline covers everything already listed (review, 2026-11-15) ──────


def window_catalog(start, days, title="Caribou", venue="Brooklyn Steel"):
    """A show on every date of the window, all on sale before anyone followed."""
    return [show(title, day=date.fromordinal(start.toordinal() + k).isoformat(), venue=venue)
            for k in range(1, days + 1)]


class TestTheBaselineSeesTheWholeWindow:
    """The baseline ended after one night's slice (8 of 56 dates), so over the
    next week every show already on sale on the other 48 dates came in as
    "New: ... announced", and a Lidarr import of hundreds of artists would
    have pushed every show they had on sale."""

    @pytest.fixture(autouse=True)
    def small_window(self, monkeypatch):
        monkeypatch.setattr(city, "FOLLOWS_WINDOW_DAYS", 6)
        monkeypatch.setattr(city, "FOLLOWS_DAYS_PER_NIGHT", 2)

    def test_shows_on_sale_on_later_slices_are_never_news(self, db, monkeypatch):
        follow("Caribou")
        follow("Elsewhere", kind="venue")
        catalog = window_catalog(TODAY, 6) + window_catalog(TODAY, 6, title="Loft party", venue="Elsewhere")
        runs = nights(monkeypatch, catalog, TODAY, 8)
        assert [n for r in runs for n in r["news"]] == []
        # Once a date has been seen, a show that appears on it is news.
        later = date.fromordinal(TODAY.toordinal() + 8)
        seen_day = city.follow_days(date.fromordinal(TODAY.toordinal() + 7))[-1]
        fresh = show("Caribou", day=seen_day, venue="Kings Theatre")
        monkeypatch.setattr(city, "harvest_for_follows", listed(catalog + [fresh]))
        got = city.run_follows(today=later, days=[seen_day])
        assert [fl.phrase(n) for n in got["news"]] == [
            "New: Caribou announced at Kings Theatre, {}".format(fl.short_date(seen_day))]

    def test_a_date_not_seen_yet_is_baseline_and_a_seen_one_is_news(self, db, monkeypatch):
        """Rewritten Nov 15 (was: the baseline stays open until every date of
        the window was asked). It is per date now."""
        follow("Caribou")
        d1, d2 = (date.fromordinal(TODAY.toordinal() + k).isoformat() for k in (1, 2))
        monkeypatch.setattr(city, "harvest_for_follows", listed([]))
        city.run_follows(today=TODAY, days=[d1])                     # d1 seen, d2 not
        monkeypatch.setattr(city, "harvest_for_follows",
                            listed([show("Caribou", day=d1, venue="A"), show("Caribou", day=d2, venue="B")]))
        got = city.run_follows(today=TODAY, days=[d1, d2])
        assert [n["venue"] for n in got["news"]] == ["A"]

    def test_a_date_a_source_failed_on_is_seen_on_its_second_ask(self, db, monkeypatch):
        follow("Caribou")
        days = [date.fromordinal(TODAY.toordinal() + k).isoformat() for k in range(1, 7)]
        monkeypatch.setattr(city, "harvest_for_follows", listed([], {"Dice.fm " + days[0]: "boom"}))
        city.run_follows(today=TODAY, days=days)              # every date asked, one failed
        conn = city._follows_conn()
        try:
            assert not fl.seen(conn, 1, days[0])
            assert all(fl.seen(conn, 1, d) for d in days[1:])
        finally:
            conn.close()
        # What the failed date lists on its next ask is still baseline.
        monkeypatch.setattr(city, "harvest_for_follows", listed([show("Caribou", day=days[0])]))
        assert city.run_follows(today=TODAY, days=days[:1])["news"] == []
        conn = city._follows_conn()
        try:
            assert fl.seen(conn, 1, days[0])
        finally:
            conn.close()

    def test_a_search_during_the_baseline_is_quiet(self, db, monkeypatch):
        follow("Caribou")
        nights(monkeypatch, [], TODAY, 1)
        city._match_follows([show("Caribou", day="2026-11-17")])
        conn = city._follows_conn()
        try:
            assert fl.news_for_day(conn, TODAY, "", []) == []
        finally:
            conn.close()


class TestABulkImportCannotFlood:
    @pytest.fixture
    def pushes(self, db, monkeypatch):
        sent = []
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append(title) or {"sent": 1})
        monkeypatch.setattr(city, "FOLLOWS_WINDOW_DAYS", 6)
        monkeypatch.setattr(city, "FOLLOWS_DAYS_PER_NIGHT", 2)
        return sent

    def test_a_lidarr_import_is_silent_while_its_baseline_runs(self, client, pushes, monkeypatch):
        for k, v in ENV.items():
            monkeypatch.setenv(k, v)
        library = [{"artistName": "Artist {}".format(i)} for i in range(60)]
        monkeypatch.setattr(city._http, "get", lidarr_get(body=library))
        assert len(client.post("/api/follows/lidarr").json()["added"]) == 60
        catalog = [ev for i in range(60) for ev in window_catalog(TODAY, 6, title="Artist {}".format(i),
                                                                   venue="Venue {}".format(i))]
        monkeypatch.setattr(city, "harvest_for_follows", listed(catalog))
        for n in range(8):
            day = date.fromordinal(TODAY.toordinal() + n)
            monkeypatch.setattr(city, "_today", lambda day=day: day)
            backups.run_follows_job()
        assert pushes == []

    def test_a_night_of_too_much_news_is_kept_as_known(self, db, pushes, monkeypatch):
        monkeypatch.setattr(city, "FOLLOWS_FLOOD_LIMIT", 10)
        for i in range(20):
            follow("Artist {}".format(i))
        end_baselines()
        flood = [show("Artist {}".format(i), day="2027-03-01", venue="Venue {}".format(i)) for i in range(20)]
        got = nightly(monkeypatch, flood)
        assert got["news"] == [] and got["hushed"] == 20
        backups.run_follows_job()
        assert pushes == []
        # A normal night still is news.
        got = nightly(monkeypatch, [show("Artist 1", day="2027-04-01", venue="Kings Theatre")])
        assert len(got["news"]) == 1


class TestOneShowIsAnnouncedOnce:
    def test_a_venue_show_under_another_title_is_the_same_show(self, db, monkeypatch):
        follow("Elsewhere", kind="venue")
        end_baselines()
        first = nightly(monkeypatch, [show("Sammy Virji", venue="Elsewhere")])
        assert len(first["news"]) == 1
        again = nightly(monkeypatch, [
            show("Sammy Virji w/ special guests", venue="Elsewhere", source="Songkick"),
            show("SAMMY VIRJI (DJ Set)", venue="Elsewhere Rooftop", source="Resident Advisor"),
        ])
        assert again["news"] == []
        # Another bill the same night is another show.
        late = nightly(monkeypatch, [show("Late: Josh Baker", venue="Elsewhere")])
        assert len(late["news"]) == 1

    def test_same_show(self):
        assert fl.same_show("B", "B w/ guests", "Elsewhere")
        assert fl.same_show("Caribou: Honey Tour", "Caribou", "Brooklyn Steel")
        assert fl.same_show("Elsewhere presents: Sammy Virji", "Sammy Virji", "Elsewhere")
        assert not fl.same_show("Comedy Night", "Josh Baker", "Elsewhere")
        assert not fl.same_show("Elsewhere presents: A", "Elsewhere presents: B", "Elsewhere")
        # Nov 15 review: a shared presenter or a generic name made one show of two.
        assert not fl.same_show("Brooklyn Comedy Collective presents: Improv Jam",
                                "Brooklyn Comedy Collective presents: Stand-up Showcase", "The Bell House")
        assert not fl.same_show("Jazz Night", "Late Night Jazz Night with Friends", "Barbes")
        assert fl.same_show("Josh Baker", "Josh Baker Live at Elsewhere", "Elsewhere")

    def test_an_artist_and_a_venue_finding_one_show_push_it_once(self, db, monkeypatch):
        sent = []
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append((title, body)) or {"sent": 1})
        follow("Caribou")
        follow("Elsewhere", kind="venue")
        end_baselines()

        async def fake(days=None):
            return {"events": [show("Caribou", day="2027-04-02", venue="Elsewhere")], "asked": 1, "errors": {}}
        monkeypatch.setattr(city, "harvest_for_follows", fake)
        backups.run_follows_job()
        assert [t for t, _b in sent] == ["New: Caribou announced at Elsewhere, Apr 2"]


class TestResidentAdvisorLineups:
    """RA bills many acts only in the line-up ("ReSolute 19th Anniversary" had
    O.BEE only there), and the line-up never reached follow matching."""

    def test_the_acts_are_read_from_ra_markup(self):
        raw = '<artist id="1">O.BEE</artist>\n<artist id="2">Adrian Mills</artist>\nO.BEE'
        assert city._ra_artists(raw) == ["O.BEE", "Adrian Mills"]
        assert city._ra_artists("Josh Baker\nSammy Virji\n") == ["Josh Baker", "Sammy Virji"]
        assert city._ra_artists("") == []

    def test_a_follow_finds_an_act_only_in_the_line_up(self):
        f = {"kind": "artist", "match_key": fl.match_key("O.BEE")}
        ev = show("ReSolute 19th Anniversary", _artists=["O.BEE", "Adrian Mills"])
        assert fl.matches(f, ev)
        assert not fl.matches(f, show("ReSolute 19th Anniversary"))

    @pytest.mark.skipif(not __import__("tests.replay", fromlist=["available"]).available(),
                        reason="no recorded fixtures")
    def test_recorded_ra_events_carry_their_acts(self, monkeypatch):
        from tests import replay
        from tests.test_sources import run
        monkeypatch.setattr(city, "ENABLED_BOROUGHS", ["brooklyn"])
        monkeypatch.setattr(city, "DEFAULT_BOROUGH", "brooklyn")
        replay.clear_caches()
        events, _ = run(monkeypatch, "resident_advisor")
        replay.clear_caches()
        assert sum(1 for e in events if e.get("_artists")) >= len(events) // 2
        assert all("<" not in a for e in events for a in e.get("_artists") or [])


# ── Per-date baseline (review, Nov 15) ───────────────────────────────────────


class TestNewsComesDateByDate:
    """BRIEF.md: a new follow stayed quiet for up to two weeks, because nothing
    was news until all 56 dates of its window had been asked (twice for a date
    a source failed on). city.md #6: once that baseline closed, a date first
    asked eight weeks out reported every show already on sale for it as
    "announced"."""

    def test_a_new_follow_reports_news_on_the_next_rotation_not_after_the_window(self, db, monkeypatch):
        follow("Caribou")
        first_night = city.follow_days(TODAY)
        catalog = []
        monkeypatch.setattr(city, "harvest_for_follows", listed(catalog))
        city.run_follows(today=TODAY)                    # night 1: its slice is seen
        # A week later the same dates come round. The window has not all been
        # asked (only 2 of 7 slices), but a show announced on a date it has
        # seen is news.
        week_on = date.fromordinal(TODAY.toordinal() + 7)
        day = [d for d in first_night if d > week_on.isoformat()][0]
        catalog.append(show("Caribou", day=day, venue="Kings Theatre"))
        got = city.run_follows(today=week_on, days=[day])
        assert [n["venue"] for n in got["news"]] == ["Kings Theatre"]

    def test_a_date_entering_the_window_is_not_announced(self, db, monkeypatch):
        """Followed Nov 15; a Jan 20 show long on sale is first asked about weeks
        later, when its date comes inside the window. That is the calendar
        moving, not an announcement."""
        follow("Brooklyn Steel", kind="venue")
        nights(monkeypatch, [], TODAY, 20)               # well past its first window
        far = date.fromordinal(TODAY.toordinal() + 80).isoformat()   # beyond every window asked
        monkeypatch.setattr(city, "harvest_for_follows",
                            listed([show("Long on sale", day=far, venue="Brooklyn Steel")]))
        later = date.fromordinal(TODAY.toordinal() + 30)
        assert city.run_follows(today=later, days=[far])["news"] == []

    def test_follows_whose_old_baseline_had_ended_keep_reporting(self, db, monkeypatch):
        """A follow that finished the old whole-window baseline has no per-date
        rows; its dates a rotation deep are adopted as seen, once."""
        f = follow("Caribou")
        conn = city._follows_conn()
        try:
            conn.execute("UPDATE follows SET baseline_done = 1 WHERE id = ?", (f["id"],))
            conn.commit()
        finally:
            conn.close()
        near = date.fromordinal(TODAY.toordinal() + 10).isoformat()
        newest = date.fromordinal(TODAY.toordinal() + city.FOLLOWS_WINDOW_DAYS).isoformat()
        monkeypatch.setattr(city, "harvest_for_follows", listed([
            show("Caribou", day=near, venue="Kings Theatre"),
            show("Caribou", day=newest, venue="Elsewhere")]))
        got = city.run_follows(today=TODAY, days=[near, newest])
        assert [n["venue"] for n in got["news"]] == ["Kings Theatre"]
        conn = city._follows_conn()
        try:
            assert fl.list_follows(conn, "", [])[0]["baseline_done"] == 2
        finally:
            conn.close()


class TestARefusedSourceIsNotAnEmptyDate:
    """city.md #12: fetchers catch their own errors and return [], so a source
    answering 403 all week read as empty dates and those dates were marked
    seen; when it came back, everything it listed was "new"."""

    def _harvest(self, monkeypatch, status):
        import asyncio

        import httpx

        def handler(request):
            return httpx.Response(status, text="")

        monkeypatch.setattr(city, "_http", city._CityFetcher(transport=httpx.MockTransport(handler)))

        async def swallowing(day):
            try:
                resp = await city._http.get("https://dice.fm/x")
                resp.raise_for_status()
            except Exception:
                return []
            return []

        monkeypatch.setattr(city, "_source_jobs",
                            lambda day, *_a: [("Dice.fm", swallowing, (day,))])
        return asyncio.run(city.harvest_for_follows(["2026-12-01"]))

    def test_a_swallowed_403_is_reported_as_that_date_failing(self, monkeypatch):
        got = self._harvest(monkeypatch, 403)
        assert list(got["errors"]) == ["Dice.fm 2026-12-01"]

    def test_a_404_is_an_answer_not_a_failure(self, monkeypatch):
        assert self._harvest(monkeypatch, 404)["errors"] == {}

    def test_a_200_is_not_a_failure(self, monkeypatch):
        assert self._harvest(monkeypatch, 200)["errors"] == {}


class TestUndoPutsAFollowBack:
    """Nov 15 review: Unfollow then Undo followed again from scratch, so the
    follow lost its found shows and seen dates and was quiet for a rotation."""

    def test_undo_restores_the_follow_its_shows_and_its_seen_dates(self, client):
        made = client.post("/api/follows", json={"kind": "artist", "name": "Caribou",
                                                 "event": show("Caribou")}).json()["follow"]
        end_baselines()
        gone = client.delete("/api/follows/{}".format(made["id"])).json()
        assert gone["removed"] == 1 and gone["undo"]
        assert client.get("/api/follows").json()["follows"] == []
        back = client.post("/api/follows/restore", json={"undo": gone["undo"]}).json()
        assert back["restored"] == 1
        body = client.get("/api/follows").json()
        assert [f["id"] for f in body["follows"]] == [made["id"]]
        assert [s["title"] for s in body["shows"]] == ["Caribou"]
        conn = city._follows_conn()
        try:
            assert fl.seen(conn, made["id"], (TODAY + timedelta(days=3)).isoformat())
        finally:
            conn.close()

    def test_a_token_works_once_and_not_for_the_other_person(self, client):
        made = client.post("/api/follows", json={"kind": "artist", "name": "Caribou"}).json()["follow"]
        token = client.delete("/api/follows/{}".format(made["id"])).json()["undo"]
        marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email(HER))
        try:
            assert client.post("/api/follows/restore", json={"undo": token}).status_code == 404
        finally:
            coreaccess.reset_viewer_email(marks[1])
            coreaccess.reset_viewer(marks[0])
        assert client.post("/api/follows/restore", json={"undo": token}).status_code == 200
        assert client.post("/api/follows/restore", json={"undo": token}).status_code == 404


class TestAnArtistsDateComingIntoTheWindow:
    """Most concerts are announced months ahead, so a followed artist's show was
    first seen when its date came into the window, and kept silent for good
    (review, Dec 24)."""

    def first_look(self, monkeypatch, days_on, ahead):
        later = date.fromordinal(TODAY.toordinal() + days_on)
        far = date.fromordinal(TODAY.toordinal() + ahead).isoformat()
        monkeypatch.setattr(city, "harvest_for_follows", listed([show("Caribou", day=far)]))
        return city.run_follows(today=later, days=[far])["news"]

    def made_on_today(self, f):
        conn = city._follows_conn()
        try:
            conn.execute("UPDATE follows SET created_at = ? WHERE id = ?",
                         (datetime(TODAY.year, TODAY.month, TODAY.day, 12).timestamp(), f["id"]))
            conn.commit()
        finally:
            conn.close()

    def test_it_is_news_said_as_coming_up(self, db, monkeypatch):
        self.made_on_today(follow("Caribou"))
        news = self.first_look(monkeypatch, 30, 80)
        assert [n["title"] for n in news] == ["Caribou"]
        assert fl.phrase(news[0]).startswith("Coming up: Caribou at Brooklyn Steel")
        title, body = fl.push_words([news[0], {**news[0], "title": "Four Tet", "event_date": "2027-03-01", "follow_name": "Four Tet"}])
        assert title == "2 shows from who you follow" and body.startswith("Caribou at")

    def test_a_date_in_the_window_when_followed_stays_its_baseline(self, db, monkeypatch):
        self.made_on_today(follow("Caribou"))
        assert self.first_look(monkeypatch, 30, 50) == []

    def test_a_table_from_before_gains_the_column(self, db):
        follow("Caribou")
        conn = city._follows_conn()
        conn.execute("ALTER TABLE follow_shows DROP COLUMN coming")
        conn.commit()
        conn.close()
        conn = city._follows_conn()
        try:
            assert "coming" in {r["name"] for r in conn.execute("PRAGMA table_info(follow_shows)")}
        finally:
            conn.close()
