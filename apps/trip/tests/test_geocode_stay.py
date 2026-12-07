"""Where you're staying: a hotel or a street address (review 2026-11-13, Fix-first #19).

Open-Meteo knows only cities, so "Hotel Carlota" found nothing and the pin fell back to the city's center. The
stay search is a ladder: Google Places API (New) Text Search with a key, else Photon (OpenStreetMap). The
shapes below are the services' own (Google's documented response; Photon's from a live read on 2026-11-14,
shortened). No test calls a real service.
"""

from __future__ import annotations

import json

import httpx
import pytest

from apps.trip import geocode
from apps.trip.tests.test_trip_new_ui import client, fake  # noqa: F401

CDMX = {"lat": 19.4326, "lon": -99.1332, "timezone": "America/Mexico_City", "country": "Mexico", "country_code": "MX"}

GOOGLE_HOTEL = {"displayName": {"text": "Hotel Carlota", "languageCode": "en"},
                "formattedAddress": "Río Amazonas 73, Renacimiento, Cuauhtémoc, 06500 Ciudad de México, CDMX, Mexico",
                "location": {"latitude": 19.4317, "longitude": -99.1623}}

PHOTON_STREET = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-99.1637645, 19.4314585]},
                 "properties": {"osm_key": "highway", "osm_value": "residential", "type": "street", "name": "Calle Río Amazonas",
                                "locality": "Colonia Cuauhtémoc", "district": "Mexico City", "country": "Mexico", "countrycode": "MX"}}
PHOTON_HOTEL = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-99.1625, 19.4318]},
                "properties": {"osm_key": "tourism", "osm_value": "hotel", "type": "house", "name": "Hotel Carlota",
                               "street": "Río Amazonas", "housenumber": "73", "locality": "Cuauhtémoc", "city": "Mexico City",
                               "country": "Mexico", "countrycode": "MX"}}


def services(google=None, google_status=200, photon=None, photon_status=200, calls=None, google_error=False):
    """One client for both rungs, recording each request: (host, method, params or body, headers)."""
    def handler(request):
        host = request.url.host
        if calls is not None:
            body = json.loads(request.content) if request.content else None
            calls.append((host, request.method, body if body is not None else dict(request.url.params), dict(request.headers)))
        if host == "places.googleapis.com":
            if google_error:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(google_status, json={"places": google or []} if google_status == 200 else {"error": {}})
        if host == "photon.komoot.io":
            return httpx.Response(photon_status, json={"type": "FeatureCollection", "features": photon or []})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    """A day's kept answers cleared, and a trip database of the test's own for the monthly count."""
    from apps.trip import db as trip_db

    geocode.reset_for_tests()
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()


class TestGooglesMonthlyCap:
    """Like Routes and AeroAPI, Places is capped by the month: at the cap the search is Photon's."""

    def test_each_google_search_counts_and_the_cap_turns_to_photon(self):
        from apps.trip import db as trip_db

        conn = trip_db.connect()
        conn.execute("INSERT INTO settings (key, value) VALUES ('places_monthly_calls', '2')")
        conn.commit()
        conn.close()
        calls = []
        c = services(google=[GOOGLE_HOTEL], photon=[PHOTON_HOTEL], calls=calls)
        at = 1796083200.0                                  # 2026-12-01 UTC
        for text in ("Hotel Carlota", "Hotel Condesa", "Hotel Roma"):
            geocode.search_stay(text, near=CDMX, key="k-test", client=c, now=lambda: at)
        assert [h for h, *_ in calls] == ["places.googleapis.com", "places.googleapis.com", "photon.komoot.io"]
        assert geocode.places_usage(at) == {"month": "2026-12", "calls": 2, "cap": 2}
        # A new month is a new count.
        geocode.search_stay("Hotel Polanco", near=CDMX, key="k-test", client=c, now=lambda: at + 31 * 86400)
        assert calls[-1][0] == "places.googleapis.com"

    def test_a_cap_of_zero_never_asks_google(self):
        from apps.trip import db as trip_db

        conn = trip_db.connect()
        conn.execute("INSERT INTO settings (key, value) VALUES ('places_monthly_calls', '0')")
        conn.commit()
        conn.close()
        calls = []
        got = geocode.search_stay("Hotel Carlota", near=CDMX, key="k-test",
                                  client=services(google=[GOOGLE_HOTEL], photon=[PHOTON_HOTEL], calls=calls))
        assert [h for h, *_ in calls] == ["photon.komoot.io"] and got["source"] == "osm"

    def test_the_default_cap(self):
        assert geocode.places_usage(0.0)["cap"] == geocode.DEFAULT_PLACES_CAP == 1000


class TestWithGoogle:
    def test_asks_google_for_name_address_and_pin_only_near_the_city(self):
        calls = []
        got = geocode.search_stay("Hotel Carlota", near=CDMX, key="k-test", client=services(google=[GOOGLE_HOTEL], calls=calls))
        assert len(calls) == 1
        host, method, body, headers = calls[0]
        assert (host, method) == ("places.googleapis.com", "POST")
        # The field mask is the Pro SKU's three fields and nothing that bills as Enterprise.
        assert headers["x-goog-fieldmask"] == "places.displayName,places.formattedAddress,places.location"
        assert headers["x-goog-api-key"] == "k-test"
        assert body["textQuery"] == "Hotel Carlota" and body["pageSize"] == 5
        assert body["locationBias"] == {"circle": {"center": {"latitude": 19.4326, "longitude": -99.1332}, "radius": 50000.0}}
        assert got["source"] == "google"
        hotel = got["results"][0]
        assert hotel["name"] == "Hotel Carlota" and (hotel["lat"], hotel["lon"]) == (19.4317, -99.1623)
        assert hotel["label"].startswith("Hotel Carlota, Río Amazonas 73")
        assert hotel["timezone"] == "America/Mexico_City" and hotel["currency"] == "MXN" and not hotel["street_only"]

    @pytest.mark.parametrize("trouble", [{"google_status": 403}, {"google_status": 429}, {"google_error": True}])
    def test_a_failing_google_falls_to_openstreetmap(self, trouble):
        calls = []
        got = geocode.search_stay("Hotel Carlota", near=CDMX, key="k-test",
                                  client=services(photon=[PHOTON_HOTEL], calls=calls, **trouble))
        assert [c[0] for c in calls] == ["places.googleapis.com", "photon.komoot.io"]
        assert got["source"] == "osm" and got["results"][0]["name"] == "Hotel Carlota"

    def test_the_key_comes_from_the_environment(self, monkeypatch):
        calls = []
        monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k-env")
        geocode.search_stay("Hotel Carlota", near=CDMX, client=services(google=[GOOGLE_HOTEL], calls=calls))
        assert calls[0][0] == "places.googleapis.com"


class TestWithoutAKey:
    def test_openstreetmap_is_asked_inside_a_box_around_the_city(self, monkeypatch):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        calls = []
        got = geocode.search_stay("Hotel Carlota", near=CDMX, client=services(photon=[PHOTON_HOTEL], calls=calls))
        assert [c[0] for c in calls] == ["photon.komoot.io"]
        params, headers = calls[0][2], calls[0][3]
        assert params["q"] == "Hotel Carlota" and params["limit"] == "5"
        assert params["bbox"] == "-99.4832,19.0826,-98.7832,19.7826"
        # A generic name: not the repository, not a person.
        assert headers["user-agent"] == geocode.USER_AGENT
        assert "github" not in headers["user-agent"].lower() and "@" not in headers["user-agent"]
        hotel = got["results"][0]
        assert got["source"] == "osm"
        assert hotel["label"] == "Hotel Carlota, Río Amazonas 73, Cuauhtémoc, Mexico City, Mexico"
        assert (hotel["lat"], hotel["lon"]) == (19.4318, -99.1625) and not hotel["street_only"]

    def test_a_street_found_without_its_number_says_so(self):
        got = geocode.search_stay("Calle Rio Amazonas 73", near=CDMX, key="", client=services(photon=[PHOTON_STREET]))
        street = got["results"][0]
        assert street["street_only"] and street["label"] == "Calle Río Amazonas, Colonia Cuauhtémoc, Mexico"

    def test_without_a_city_it_asks_without_a_box(self):
        calls = []
        geocode.search_stay("Hotel Carlota", near=None, key="", client=services(photon=[PHOTON_HOTEL], calls=calls))
        assert "bbox" not in calls[0][2]

    def test_openstreetmap_down_is_said_plainly(self):
        with pytest.raises(geocode.Unavailable):
            geocode.search_stay("Hotel Carlota", near=CDMX, key="", client=services(photon_status=503))


class TestTheCache:
    def test_the_same_line_near_the_same_city_is_one_request_for_a_day(self):
        calls, clock = [], [1000.0]
        c = services(photon=[PHOTON_HOTEL], calls=calls)
        geocode.search_stay("Hotel Carlota", near=CDMX, key="", client=c, now=lambda: clock[0])
        geocode.search_stay(" hotel  carlota ", near=CDMX, key="", client=c, now=lambda: clock[0] + 60)
        assert len(calls) == 1
        geocode.search_stay("Hotel Carlota", near={"lat": 48.85, "lon": 2.35}, key="", client=c, now=lambda: clock[0] + 60)
        assert len(calls) == 2                       # another city is another question
        geocode.search_stay("Hotel Carlota", near=CDMX, key="", client=c, now=lambda: clock[0] + geocode.KEEP_SECONDS + 1)
        assert len(calls) == 3

    def test_a_one_letter_line_asks_nothing(self):
        calls = []
        assert geocode.search_stay("h", near=CDMX, key="", client=services(calls=calls)) == {"results": [], "source": None}
        assert calls == []


class TestTheRoute:
    def test_a_stay_goes_to_the_stay_search_with_the_city(self, client, monkeypatch):
        seen = []
        monkeypatch.setattr(geocode, "search_stay", lambda q, near: seen.append((q, near)) or {"results": [], "source": "osm"})
        r = client.post("/api/trip/trips/geocode", json={"q": "Hotel Carlota", "kind": "stay", "near": {"lat": 19.4, "lon": -99.1}})
        assert r.json() == {"results": [], "source": "osm"}
        assert seen == [("Hotel Carlota", {"lat": 19.4, "lon": -99.1})]
        assert client.post("/api/trip/trips/geocode", json={"q": "x", "kind": "planet"}).status_code == 400

    def test_a_failure_is_a_502(self, client, monkeypatch):
        def down(q, near):
            raise geocode.Unavailable("The place search could not be reached.")
        monkeypatch.setattr(geocode, "search_stay", down)
        assert client.post("/api/trip/trips/geocode", json={"q": "Hotel", "kind": "stay"}).status_code == 502
