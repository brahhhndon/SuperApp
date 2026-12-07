"""Transit times (transit.py): a walk without a key; with one, Google Routes computeRoutes with only duration
and distance in the field mask (Essentials), a departure time for transit, kept a week, inside a monthly cap,
and a walk again when Google refuses. Google is a MockTransport: no test reaches it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from apps.trip import transit
from apps.trip.tests.test_trip_list import add, conn  # noqa: F401

L = "aaaaaaaa-0000-0000-0000-00000000000a"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
ALFAMA = {"lat": 38.7110, "lon": -9.1300}
BELEM = {"lat": 38.6979, "lon": -9.2061}           # about 6.7 km away
NEXT_DOOR = {"lat": 38.7115, "lon": -9.1305}


def stop(sid, starts, at, ends=None):
    return {"id": sid, "name": sid, "starts": starts, "ends": ends, "places": [{"lat": at["lat"], "lon": at["lon"]}]}


DAY = {"days": [{"date": "2026-12-02", "stops": [
    stop("castle", 10 * 60, ALFAMA, ends=11 * 60 + 30), stop("tower", 13 * 60, BELEM),
    {"id": "nowhere", "name": "Somewhere", "starts": 15 * 60, "places": []},
    stop("cafe", 16 * 60, NEXT_DOOR)]}]}


@pytest.fixture
def lisbon(conn):
    add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", timezone="Europe/Lisbon")
    return conn


@pytest.fixture
def keyed(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-maps-key")


def google(seen, status=200, body=None):
    def handler(request):
        seen.append(request)
        return httpx.Response(status, json=body if body is not None else
                              {"routes": [{"duration": "1500s", "distanceMeters": 7400}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


class TestWithoutAKey:
    def test_every_leg_is_a_walk_and_says_why(self, lisbon, monkeypatch):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        seen = []
        out = transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        assert out["configured"] is False and "not configured" in out["reason"]
        assert [(leg["from"], leg["to"]) for leg in out["legs"]] == [("castle", "tower"), ("tower", "cafe")]
        first = out["legs"][0]
        assert first["transit"] is None and first["best"]["source"] == "estimate" and first["best"]["mode"] == "walk"
        assert seen == []


class TestWithGoogle:
    def test_the_departure_window_is_judged_on_the_clock_it_was_given(self, lisbon, keyed, monkeypatch):
        # ask() read the real clock while route() used the one passed in (Nov 20): a year on, the
        # same day asked with the same `now` lost its departure time.
        monkeypatch.setattr(transit, "_now", lambda: NOW + timedelta(days=365))
        seen = []
        transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        assert json.loads(seen[0].content)["departureTime"] == "2026-12-02T11:30:00Z"

    def test_the_request_is_essentials_only(self, lisbon, keyed):
        seen = []
        out = transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        req = seen[0]
        assert str(req.url) == "https://routes.googleapis.com/directions/v2:computeRoutes"
        assert req.headers["X-Goog-Api-Key"] == "test-maps-key"
        assert req.headers["X-Goog-FieldMask"] == "routes.duration,routes.distanceMeters"
        body = json.loads(req.content)
        assert body["travelMode"] == "TRANSIT" and "routingPreference" not in body
        # Leaving when the castle ends, 11:30 in Lisbon (UTC in winter).
        assert body["departureTime"] == "2026-12-02T11:30:00Z"
        assert body["origin"] == {"location": {"latLng": {"latitude": 38.711, "longitude": -9.13}}}
        leg = out["legs"][0]
        assert leg["transit"] == {"minutes": 25, "meters": 7400, "mode": "transit", "source": "google"}
        assert leg["best"] == leg["transit"]
        # The leg back next door is a walk: no call for it.
        assert len(seen) == 2 and out["legs"][1]["transit"]["minutes"] == 25

    def test_kept_a_week_so_the_day_is_asked_once(self, lisbon, keyed):
        seen = []
        transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        assert len(seen) == 2
        assert transit.usage(lisbon, NOW)["calls"] == 2

    def test_the_monthly_cap_falls_back_to_walking(self, lisbon, keyed):
        lisbon.execute("INSERT INTO settings (key, value) VALUES ('transit_monthly_calls', '0')")
        lisbon.commit()
        seen = []
        out = transit.legs("2026-12-02", L, client=google(seen), built=DAY, now=NOW)
        assert seen == [] and out["legs"][0]["best"]["mode"] == "walk"

    def test_a_key_without_the_routes_api_falls_back_and_says_so(self, lisbon, keyed):
        out = transit.legs("2026-12-02", L, client=google([], status=403, body={}), built=DAY, now=NOW)
        assert out["legs"][0]["best"]["mode"] == "walk"
        assert "enable the Routes API" in out["error"]

    def test_a_refusal_is_kept_briefly_so_it_does_not_spend_the_cap(self, lisbon, keyed):
        seen = []
        for _ in range(5):
            assert transit.route(ALFAMA, BELEM, "transit", NOW, lisbon, google(seen, status=429, body={}), NOW) is None
        assert len(seen) == 1 and transit.usage(lisbon, NOW)["calls"] == 1
        # Asked again once the short wait is over, and an answer then is kept the week as always.
        later = NOW + timedelta(minutes=transit.ERROR_KEEP_MINUTES + 1)
        assert transit.route(ALFAMA, BELEM, "transit", NOW, lisbon, google(seen), later)["minutes"] == 25
        assert transit.route(ALFAMA, BELEM, "transit", NOW, lisbon, google(seen), later + timedelta(days=3))["minutes"] == 25
        assert len(seen) == 2

    def test_no_transit_there_is_a_walk(self, lisbon, keyed):
        out = transit.legs("2026-12-02", L, client=google([], body={}), built=DAY, now=NOW)
        assert out["legs"][0]["transit"] is None and out["legs"][0]["best"]["mode"] == "walk"

    def test_a_departure_beyond_googles_window_is_not_sent(self):
        far = datetime(2027, 6, 1, tzinfo=timezone.utc)
        assert "departureTime" not in transit.request_body(ALFAMA, BELEM, "transit", far, now=NOW)
        assert transit.request_body(ALFAMA, BELEM, "drive", None, now=NOW)["routingPreference"] == "TRAFFIC_UNAWARE"


class TestLeaveBy:
    def test_the_faster_of_a_walk_and_transit_with_five_minutes_over(self, lisbon, keyed):
        out = transit.leave_by(ALFAMA, "tower", None, L, client=google([]), built=DAY, now=NOW)
        assert out["best"]["mode"] == "transit" and out["leave"] == 13 * 60 - 25 - 5
        assert out["walk"]["minutes"] > 25

    def test_it_leaves_now_so_each_hour_is_its_own_answer(self, lisbon, keyed):
        """Noon's Metro time is not 9pm's: the departure is sent, and the kept answer is the hour's."""
        seen = []
        transit.leave_by(ALFAMA, "tower", None, L, client=google(seen), built=DAY, now=NOW)
        assert json.loads(seen[0].content)["departureTime"] == "2026-12-02T09:00:00Z"
        transit.leave_by(ALFAMA, "tower", None, L, client=google(seen), built=DAY, now=NOW + timedelta(minutes=20))
        assert len(seen) == 1                       # the same hour: kept
        transit.leave_by(ALFAMA, "tower", None, L, client=google(seen), built=DAY, now=NOW + timedelta(hours=12))
        assert len(seen) == 2 and json.loads(seen[1].content)["departureTime"] == "2026-12-02T21:00:00Z"

    def test_without_a_key_it_is_the_walk(self, lisbon, monkeypatch):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        out = transit.leave_by(ALFAMA, "tower", None, L, built=DAY, now=NOW)
        assert out["configured"] is False and out["best"]["mode"] == "walk"
        assert out["leave"] == 13 * 60 - out["walk"]["minutes"] - 5

    def test_a_stop_not_in_the_plan_or_without_a_pin(self, lisbon):
        with pytest.raises(LookupError):
            transit.leave_by(ALFAMA, "gone", None, L, built=DAY)
        with pytest.raises(ValueError):
            transit.leave_by(ALFAMA, "nowhere", None, L, built=DAY)
