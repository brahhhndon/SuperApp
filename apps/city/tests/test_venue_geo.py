"""Venue pins for the map (venue_geo.py and the `/venues/locate` route).

Listings' own points are read from the recorded fixtures; Photon is a fake
`get` shaped like its GeoJSON answer, so nothing here reaches the network.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import city
import ranking
import venue_geo as vg
from core import access as coreaccess
from tests import replay
from tests.test_sources import FETCHERS, RECORDED_BOROUGHS

HER = "jordan@example.test"


class Reply:
    def __init__(self, status=200, features=None):
        self.status_code = status
        self._features = features or []

    def json(self):
        return {"type": "FeatureCollection", "features": self._features}


def feature(lat, lon, name="Somewhere", **props):
    return {"geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {"name": name, **props}}


class FakeGet:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return self.replies.pop(0) if self.replies else Reply()


@pytest.fixture
def conn(tmp_path):
    c = vg.connect(str(tmp_path / "saved.db"))
    yield c
    c.close()


# ── Keys and points ──────────────────────────────────────────────────────────


class TestKeys:
    def test_a_venue_is_its_folded_name(self):
        assert vg.venue_key("The Bell House") == vg.venue_key("the bell house!") == "v:the bell house"
        assert vg.venue_key("Café Erzulie") == "v:cafe erzulie"

    @pytest.mark.parametrize("venue", ["", "See listing", "Brooklyn", "Brooklyn park", "r/Brooklyn", "TBA"])
    def test_a_name_that_names_no_place_has_no_key(self, venue):
        assert vg.venue_key(venue) == ""

    def test_an_address_stands_in_for_a_missing_name(self):
        assert vg.venue_key("See listing", "149 7th St, Brooklyn") == "a:149 7th st brooklyn"
        assert vg.venue_key("", "Brooklyn, NY") == ""          # no house number: not a place


class TestListingCoords:
    def test_a_point_in_the_city(self):
        assert vg.listing_coords("40.67354", -73.99158) == {"lat": 40.67354, "lon": -73.99158}

    @pytest.mark.parametrize("lat,lon", [
        (41.8781136, -87.6297982),        # Chicago, from a Luma page
        (40.7127753, -74.0059728),        # "New York, NY": City Hall
        (40.73061, -73.935242),           # Eventbrite's New York stand-in
        (None, -73.9), ("x", "y"), (float("nan"), -73.9),
    ])
    def test_refused(self, lat, lon):
        assert vg.listing_coords(lat, lon) == {}

    def test_parks_pairs(self):
        assert vg.parse_pair("40.86169815063476600, -73.93350219726562000") == {"lat": 40.861698, "lon": -73.933502}
        assert vg.parse_pair("") == {}


# ── The listings ─────────────────────────────────────────────────────────────


@pytest.mark.skipif(not replay.available(), reason="no recorded fixtures")
class TestListingsCarryPoints:
    # Recorded counts: events with a point, of events (test_sources.EXPECTED).
    PLACED = {"eventbrite": 22, "dice": 7, "songkick": 61, "luma": 3, "nyc_parks": 15}

    @pytest.mark.parametrize("source", sorted(PLACED))
    def test_points_from_the_source(self, monkeypatch, source):
        monkeypatch.setattr(city, "ENABLED_BOROUGHS", list(RECORDED_BOROUGHS))
        monkeypatch.setattr(city, "DEFAULT_BOROUGH", RECORDED_BOROUGHS[0])
        replay.clear_caches()
        replayer = replay.install(monkeypatch, source)
        events = replay.run(FETCHERS[source]())
        replay.clear_caches()
        assert replayer.misses == []
        placed = [e for e in events if "lat" in e]
        assert len(placed) == self.PLACED[source]
        assert all(vg.in_city(e["lat"], e["lon"]) for e in placed)

    def test_luma_hides_an_obfuscated_address(self):
        ev = {"coordinate": {"latitude": 40.7414, "longitude": -73.9835}}
        assert city._luma_coords(ev, {"mode": "obfuscated"}) == {}
        assert city._luma_coords(ev, {"mode": "shown"}) == {"lat": 40.7414, "lon": -73.9835}


def test_dedupe_keeps_a_point_from_the_duplicate():
    a = {"title": "Big Show", "_event_date": "2026-11-20", "venue": "Elsewhere", "description": "x" * 50,
         "url": "https://a.test", "image_url": "https://a.test/i.jpg", "time": "8:00pm"}
    b = {"title": "Big Show", "_event_date": "2026-11-20", "venue": "Elsewhere", "lat": 40.7066, "lon": -73.9232}
    merged = ranking._dedupe_events([a, b])
    assert len(merged) == 1 and merged[0]["lat"] == 40.7066 and merged[0]["lon"] == -73.9232


# ── The venue table ──────────────────────────────────────────────────────────


class TestTable:
    def test_listed_points_are_kept_and_stamped(self, conn):
        vg.remember_listed(conn, [{"venue": "The Bell House", "lat": 40.67354, "lon": -73.99158}])
        events = [{"venue": "the bell house"}, {"venue": "Nowhere Known"}, {"venue": "Elsewhere", "lat": 40.7, "lon": -73.92}]
        todo = vg.stamp(conn, events)
        assert events[0] == {"venue": "the bell house", "lat": 40.67354, "lon": -73.99158, "geo": "listing"}
        assert "lat" not in events[1]
        assert events[2]["geo"] == "listing"
        assert [t[0] for t in todo] == ["v:nowhere known"]

    def test_locate_answers_in_order_and_once_per_venue(self, conn):
        vg.remember_listed(conn, [{"venue": "Kings Theatre", "lat": 40.646, "lon": -73.95738}])
        pins, todo = vg.locate(conn, [{"venue": "A Bar"}, {"venue": "Kings Theatre"}, {"venue": "a bar"}, {"venue": ""}])
        assert pins[0] is None and pins[1]["origin"] == "listing" and pins[2] is None and pins[3] is None
        assert todo == [("v:a bar", "A Bar", "")]

    def test_a_miss_is_not_asked_again_for_a_month(self, conn):
        vg.run(conn, [("v:gone", "Gone", "")], FakeGet(Reply(features=[])), sleep=lambda s: None, now=lambda: 1000.0)
        assert vg.locate(conn, [{"venue": "Gone"}], now=1000.0 + 86400)[1] == []
        assert vg.locate(conn, [{"venue": "Gone"}], now=1000.0 + 31 * 86400)[1] == [("v:gone", "Gone", "")]


class TestPhoton:
    def test_the_request(self):
        get = FakeGet(Reply(features=[feature(40.6735, -73.9916, name="", housenumber="149", street="7th Street")]))
        assert vg.photon("The Bell House", "149 7th St, Brooklyn", get) == {"lat": 40.6735, "lon": -73.9916}
        call = get.calls[0]
        assert call["url"] == vg.PHOTON_URL
        assert call["params"]["q"] == "149 7th St, Brooklyn"            # the door, by its number
        assert call["params"]["bbox"] == "-74.27,40.48,-73.68,40.93"
        ua = call["headers"]["User-Agent"]
        assert "@" not in ua and "github" not in ua.lower() and "super-app" not in ua.lower()

    def test_a_bare_name_is_searched_in_new_york(self):
        get = FakeGet(Reply(features=[]))
        vg.photon("Union Pool", "", get)
        assert get.calls[0]["params"]["q"] == "Union Pool, New York"

    def test_a_match_outside_the_city_is_skipped(self):
        get = FakeGet(Reply(features=[feature(41.88, -87.63, name="Union Pool"), feature(40.7191, -73.9504, name="Union Pool")]))
        assert vg.photon("Union Pool", "", get) == {"lat": 40.7191, "lon": -73.9504}

    def test_a_run_is_spaced_capped_and_stops_at_a_refusal(self, conn):
        sleeps = []
        get = FakeGet(Reply(features=[feature(40.71, -73.95, name="Alpha Bar")]), Reply(status=429), Reply())
        todo = [("v:alpha", "Alpha", ""), ("v:b", "B", ""), ("v:c", "C", "")]
        result = vg.run(conn, todo, get, sleep=sleeps.append)
        assert result == {"asked": 2, "found": 1, "missed": 0}
        assert sleeps == [vg.SPACING_SECONDS]
        assert len(get.calls) == 2
        # The refused one is not recorded as a miss: it is asked again later.
        assert [t[0] for t in vg.locate(conn, [{"venue": "B"}])[1]] == ["v:b"]

    def test_a_result_that_is_not_the_venue_is_refused(self):
        """Live, "Elsewhere, Williamsburg / Greenpoint, Brooklyn, NY" came back
        as the Greenpoint WWI Memorial, and it was taken as Elsewhere's pin."""
        get = FakeGet(Reply(features=[feature(40.7236, -73.9512, name="Greenpoint WWI Memorial")]))
        assert vg.photon("Elsewhere", "Williamsburg / Greenpoint, Brooklyn, NY", get) is None
        get = FakeGet(Reply(features=[feature(40.72, -73.95, name="Greenpoint WWI Memorial"),
                                      feature(40.7096, -73.9232, name="Elsewhere")]))
        assert vg.photon("Elsewhere", "", get) == {"lat": 40.7096, "lon": -73.9232}

    @pytest.mark.parametrize("venue,address,props,ok", [
        ("Elsewhere", "", {"name": "Elsewhere"}, True),
        ("The Bell House", "", {"name": "Bell House"}, True),
        ("Union Pool", "", {"name": "Union Pool Bar"}, True),
        ("Café Erzulie", "", {"name": "Cafe Erzulie"}, True),
        ("Brooklyn Steel", "", {"name": "Brooklyn Bowl"}, False),
        ("Elsewhere", "", {"name": "Greenpoint WWI Memorial"}, False),
        ("Elsewhere", "", {}, False),
        ("The Bell House", "149 7th St, Brooklyn", {"housenumber": "149", "street": "7th Street"}, True),
        ("The Bell House", "149 7th St, Brooklyn", {"housenumber": "7", "street": "7th Street"}, False),
        ("The Bell House", "149 7th St, Brooklyn", {"name": "The Bell House"}, True),
        # One shared word is another place (Nov 15 review: each was True).
        ("Union Pool", "", {"name": "Union Hall"}, False),
        ("Union Hall", "", {"name": "Union Square"}, False),
        ("Good Room", "", {"name": "Good Luck Dumpling"}, False),
        ("Blue Note", "", {"name": "Blue Bottle Coffee"}, False),
        ("Music Hall of Williamsburg", "", {"name": "Williamsburg Bridge"}, False),
        ("Brooklyn Museum", "", {"name": "Brooklyn Children's Museum"}, False),
        ("Baby's All Right", "", {"name": "Babys All Right"}, True),
    ])
    def test_plausible(self, venue, address, props, ok):
        assert vg.plausible(venue, address, props) is ok

    def test_a_pin_kept_before_the_name_check_is_asked_again(self, conn):
        vg._put(conn, "v:elsewhere", "Elsewhere", "", 40.7236, -73.9512, "osm", vg.NAME_CHECKED_SINCE - 86400)
        vg._put(conn, "v:union pool", "Union Pool", "", 40.7191, -73.9504, "osm", vg.NAME_CHECKED_SINCE + 60)
        conn.commit()
        pins, todo = vg.locate(conn, [{"venue": "Elsewhere"}, {"venue": "Union Pool"}],
                               now=vg.NAME_CHECKED_SINCE + 120)
        assert pins[0] is None and [t[0] for t in todo] == ["v:elsewhere"]
        assert pins[1]["origin"] == "osm"

    def test_the_cap(self, conn):
        get = FakeGet()
        todo = [("v:{}".format(i), str(i), "") for i in range(vg.RUN_LIMIT + 5)]
        assert vg.run(conn, todo, get, sleep=lambda s: None)["asked"] == vg.RUN_LIMIT


# ── The route ────────────────────────────────────────────────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(city, "SAVED_DB", str(tmp_path / "saved.db"))
    monkeypatch.setattr(city, "_venue_queue", {})
    monkeypatch.setattr(city, "_venue_seen", {})
    monkeypatch.setattr(city, "_venue_state", {"running": False, "backoff_until": 0.0})
    with TestClient(city.app) as c:
        yield c


class TestRoute:
    def test_known_and_unknown(self, client, monkeypatch):
        conn = city._venues_conn()
        vg.remember_listed(conn, [{"venue": "Barclays Center", "lat": 40.68266, "lon": -73.97528}])
        conn.close()
        r = client.post("/api/venues/locate", json={"venues": [{"venue": "Barclays Center"}, {"venue": "Mystery"}]})
        assert r.status_code == 200
        body = r.json()
        assert body["pins"][0] == {"lat": 40.68266, "lon": -73.97528, "origin": "listing"}
        assert body["pins"][1] is None
        assert body["pending"] == 0                     # lookups are off under pytest

    def test_a_lookup_runs_once_and_the_next_ask_has_the_pin(self, client, monkeypatch):
        get = FakeGet(Reply(features=[feature(40.7191, -73.9504, name="Union Pool")]))
        monkeypatch.setattr(city, "VENUE_LOOKUPS_ENABLED", True)
        monkeypatch.setattr(city, "_venue_get", lambda: (type("C", (), {"close": lambda self: None})(), get))
        monkeypatch.setattr(city, "_spawn_venue_lookups", city._run_venue_lookups)   # inline, no thread
        city._note_venues_seen([{"venue": "Union Pool"}])                          # a search listed it
        first = client.post("/api/venues/locate", json={"venues": [{"venue": "Union Pool"}]}).json()
        assert first["pins"] == [None] and first["pending"] == 1
        second = client.post("/api/venues/locate", json={"venues": [{"venue": "Union Pool"}]}).json()
        assert second["pins"] == [{"lat": 40.7191, "lon": -73.9504, "origin": "osm"}]
        assert len(get.calls) == 1

    def test_a_refusal_backs_off(self, client, monkeypatch):
        get = FakeGet(Reply(status=429))
        monkeypatch.setattr(city, "VENUE_LOOKUPS_ENABLED", True)
        monkeypatch.setattr(city, "_venue_get", lambda: (type("C", (), {"close": lambda self: None})(), get))
        monkeypatch.setattr(city, "_spawn_venue_lookups", city._run_venue_lookups)
        city._note_venues_seen([{"venue": "A"}, {"venue": "B"}])
        client.post("/api/venues/locate", json={"venues": [{"venue": "A"}]})
        client.post("/api/venues/locate", json={"venues": [{"venue": "B"}]})
        assert len(get.calls) == 1
        assert city._venue_state["backoff_until"] > 0

    def test_bad_bodies(self, client):
        assert client.post("/api/venues/locate", json={"venues": "x"}).status_code == 400
        assert client.post("/api/venues/locate", json=[]).status_code == 400

    def test_she_may_ask(self, client):
        marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email(HER))
        try:
            assert coreaccess.partner_allows("POST", "/api/city/venues/locate")
            assert client.post("/api/venues/locate", json={"venues": []}).json() == {
                "success": True, "pins": [], "pending": 0}
        finally:
            coreaccess.reset_viewer_email(marks[1])
            coreaccess.reset_viewer(marks[0])


def test_search_answers_carry_pins(client, monkeypatch):
    """The search route stamps pins from the table on every answer, a cached one too."""
    conn = city._venues_conn()
    vg.remember_listed(conn, [{"venue": "Elsewhere", "lat": 40.7066, "lon": -73.9232}])
    conn.close()

    async def fake_search(*a, **k):
        return {"success": True, "data": {"events": [{"title": "X", "venue": "Elsewhere"}]}}

    monkeypatch.setattr(city, "search_events_free", fake_search)
    r = client.post("/api/events", json={"date": "2026-11-20"})
    ev = r.json()["data"]["events"][0]
    assert (ev["lat"], ev["lon"], ev["geo"]) == (40.7066, -73.9232, "listing")



class TestOneNameTwoPlaces:
    """Nov 15 review: pins were keyed by name alone, so one listing's point for
    "Rooftop" or "Library" was stamped onto every event at a venue so named."""

    def test_a_room_name_is_not_a_place(self):
        for name in ("Rooftop", "Main Stage", "Library", "The Backyard"):
            assert vg.venue_key(name) == ""

    def test_a_pin_from_another_address_is_not_used(self, conn):
        vg._put(conn, "v:public records", "Public Records", "233 Butler St, Brooklyn",
                40.6807, -73.9871, "listing", 1.0)
        conn.commit()
        pins, todo = vg.locate(conn, [
            {"venue": "Public Records", "address": "233 Butler St"},
            {"venue": "Public Records", "address": "99 Other Ave, Queens"},
            {"venue": "Public Records"},
        ], now=2.0)
        assert pins[0]["lat"] == 40.6807
        assert pins[1] is None and todo == []
        assert pins[2]["lat"] == 40.6807



class TestLookupsStayPolite:
    """Nov 15 review #14: one run drained the whole queue (RUN_LIMIT did not
    limit anything), the queue had no bound, and `/venues/locate` queued any
    string a caller sent, each becoming a permanent row."""

    @pytest.fixture
    def lookups(self, client, monkeypatch):
        get = FakeGet(Reply(features=[]))
        monkeypatch.setattr(city, "VENUE_LOOKUPS_ENABLED", True)
        monkeypatch.setattr(city, "_venue_get", lambda: (type("C", (), {"close": lambda self: None})(), get))
        monkeypatch.setattr(city, "_spawn_venue_lookups", city._run_venue_lookups)
        monkeypatch.setattr(vg, "SPACING_SECONDS", 0)
        monkeypatch.setattr(vg._time, "sleep", lambda s: None)
        return get

    def test_one_run_asks_at_most_run_limit(self, client, lookups, monkeypatch):
        monkeypatch.setattr(vg, "RUN_LIMIT", 3)
        events = [{"venue": "Venue {}".format(i)} for i in range(10)]
        city._place_events(events, look_up=True)
        assert len(lookups.calls) == 3
        assert len(city._venue_queue) == 7
        # And the next run waits for the gap.
        city._queue_venue_lookups([])
        assert len(lookups.calls) == 3

    def test_locate_does_not_queue_a_name_no_search_returned(self, client, lookups):
        body = client.post("/api/venues/locate", json={"venues": [{"venue": "Made Up %d" % i}
                                                                  for i in range(50)]}).json()
        assert body["pending"] == 0
        assert lookups.calls == [] and city._venue_queue == {}

    def test_the_queue_is_bounded(self, client, monkeypatch):
        monkeypatch.setattr(city, "VENUE_QUEUE_LIMIT", 5)
        city._queue_venue_lookups([("v:%d" % i, str(i), "") for i in range(20)])
        assert len(city._venue_queue) == 5
