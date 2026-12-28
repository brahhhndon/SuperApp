"""The new-trip flow's server half (2026-11-11): finding a place, a stop or a place added to an empty trip
(and taken back), the empty plan with its own days and the trip's own money and pin, and changing a trip.

Run against `FakeNotion`, the real client over an in-memory Notion.
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import creation, db as trip_db, edits, geocode, notion, plan, routes, scope
from apps.trip.tests.fake_notion import TRAVEL_PLANS, FakeNotion

TODAY = date(2026, 11, 11)
REQUEST = {"name": "Paris", "start": "2026-12-01", "end": "2026-12-04", "where": "Paris, France", "timezone": "Europe/Paris",
           "currency": "EUR", "home": {"lat": 48.8566, "lon": 2.3522, "label": "The flat", "address": "12 Rue de Rivoli"}}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_TRIPS", TRAVEL_PLANS)
    monkeypatch.setattr(creation, "BACKGROUND", False)
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)
    monkeypatch.setattr(edits, "_follow", lambda trip_id=None: None)           # no calendar in these tests
    return FakeNotion()


@pytest.fixture
def trip(fake):
    """A Paris trip made by the app, set up to its end: its id."""
    return creation.create(fake, REQUEST)["id"]


@pytest.fixture
def client(fake, monkeypatch):
    monkeypatch.setattr(routes, "Client", lambda: fake)
    monkeypatch.setattr(edits, "Client", lambda: fake)
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/trip")
    return TestClient(app)


def row(trip_id):
    conn = trip_db.connect()
    try:
        return conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
    finally:
        conn.close()


# ── Finding a place ──────────────────────────────────────────────────────────

PARIS = {"name": "Paris", "latitude": 48.85341, "longitude": 2.3488, "country": "France", "country_code": "FR",
         "admin1": "Île-de-France", "timezone": "Europe/Paris"}


def service(results, status=200, calls=None):
    def handler(request):
        if calls is not None:
            calls.append(dict(request.url.params))
        return httpx.Response(status, json={"results": results} if results is not None else {})
    return httpx.Client(transport=httpx.MockTransport(handler))


class TestFindingAPlace:
    @pytest.fixture(autouse=True)
    def fresh(self):
        geocode.reset_for_tests()

    def test_a_place_answers_what_a_trip_needs(self):
        got = geocode.search("Paris", client=service([PARIS]))
        assert got == [{"name": "Paris", "label": "Paris, Île-de-France, France", "region": "Île-de-France", "country": "France",
                        "country_code": "FR", "lat": 48.85341, "lon": 2.3488, "timezone": "Europe/Paris", "currency": "EUR"}]

    @pytest.mark.parametrize("code,currency", [("MX", "MXN"), ("JP", "JPY"), ("GB", "GBP"), ("US", "USD"), ("DE", "EUR"), ("ZZ", None)])
    def test_the_currency_is_of_the_country_and_unknown_is_none_not_a_guess(self, code, currency):
        assert geocode.currency_of(code) == currency

    def test_a_result_without_a_pin_or_a_zone_is_left_out(self):
        got = geocode.search("Atlantis", client=service([{**PARIS, "latitude": None}, {**PARIS, "timezone": None}, PARIS]))
        assert len(got) == 1

    def test_a_query_of_one_letter_asks_nothing_and_a_long_one_is_cut(self):
        calls = []
        assert geocode.search("p", client=service([PARIS], calls=calls)) == [] and calls == []
        geocode.search("x" * 500, client=service([PARIS], calls=calls))
        assert len(calls[0]["name"]) == geocode.MAX_QUERY

    def test_the_same_city_twice_is_one_request_for_a_day(self):
        calls, clock = [], [1000.0]
        geocode.search("Paris", client=service([PARIS], calls=calls), now=lambda: clock[0])
        geocode.search("  paris ", client=service([PARIS], calls=calls), now=lambda: clock[0] + 60)
        assert len(calls) == 1
        geocode.search("Paris", client=service([PARIS], calls=calls), now=lambda: clock[0] + geocode.KEEP_SECONDS + 1)
        assert len(calls) == 2

    @pytest.mark.parametrize("status", [429, 500])
    def test_a_service_that_fails_is_said_plainly(self, status):
        with pytest.raises(geocode.Unavailable):
            geocode.search("Paris", client=service([], status=status))

    def test_through_the_route_and_a_failure_is_a_502(self, client, monkeypatch):
        monkeypatch.setattr(geocode, "search", lambda q: [{"name": q}])
        assert client.post("/api/trip/trips/geocode", json={"q": "Paris"}).json() == {"results": [{"name": "Paris"}]}
        assert client.post("/api/trip/trips/geocode", json={"q": 5}).status_code == 400
        assert client.post("/api/trip/trips/geocode", json={}).status_code == 400
        assert client.get("/api/trip/trips/geocode").status_code in (404, 405)       # never a read

        def down(q):
            raise geocode.Unavailable("The place search could not be reached.")
        monkeypatch.setattr(geocode, "search", down)
        r = client.post("/api/trip/trips/geocode", json={"q": "Paris"})
        assert r.status_code == 502 and "place search" in r.json()["detail"]


# ── The empty plan ───────────────────────────────────────────────────────────

class TestTheEmptyPlan:
    def test_a_new_trip_has_its_days_and_no_stops(self, trip):
        out = plan.build(TODAY, trip_id=trip)
        assert out["synced"] is True and out["counts"]["stops"] == 0
        assert [d["date"] for d in out["days"]] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
        assert [d["label"] for d in out["days"]][0] == "Tue Dec 1" and all(d["stops"] == [] for d in out["days"])
        assert (out["trip"]["name"], out["trip"]["start"], out["trip"]["end"]) == ("Paris", "2026-12-01", "2026-12-04")
        assert out["trip"]["days_until"] == 20

    def test_its_own_money_and_pin_are_in_the_plan(self, trip):
        config = plan.build(TODAY, trip_id=trip)["config"]
        assert (config["currency"], config["timezone"], config["is_default"]) == ("EUR", "Europe/Paris", False)
        assert (config["home"]["lat"], config["home"]["lon"]) == (48.8566, 2.3522)
        assert config["currency_word"] and config["currency_symbol"] and config["fx_quote"] == "USD"

    def test_the_first_stop_keeps_the_trips_other_days(self, trip, fake):
        edits.create_stop("2026-12-02", name="Louvre", kind="See", client=fake, trip_id=trip)
        out = plan.build(TODAY, trip_id=trip)
        # The other days are still there to add to (review 2026-12-24: they went with the first stop).
        assert [(d["date"], [s["name"] for s in d["stops"]]) for d in out["days"]] == [
            ("2026-12-01", []), ("2026-12-02", ["Louvre"]), ("2026-12-03", []), ("2026-12-04", [])]


# ── A stop of its own, a place, and taking them back ─────────────────────────

class TestAddingToATrip:
    def test_a_stop_without_a_place_is_written_to_notion_in_the_template_columns(self, trip, fake):
        stop = edits.create_stop("2026-12-02", name="  Louvre  ", kind="See", clock="10:30", notes="Book ahead",
                                 client=fake, trip_id=trip)
        props = stop["props"]
        assert props["Stop"] == "Louvre" and props["Kind"] == "See" and props["Day"] == "Wed Dec 2" and props["Time"] == "10:30"
        assert props["Notes"] == "Book ahead" and props["Order"] == 1 and not props.get("Place")
        assert "2026-12-02T10:30" in json.dumps(props["Date"])
        assert fake.made("POST /pages") >= 1

    def test_the_next_stop_on_a_day_goes_last(self, trip, fake):
        first = edits.create_stop("2026-12-02", name="Louvre", client=fake, trip_id=trip)
        second = edits.create_stop("2026-12-02", name="Dinner", kind="Eat", client=fake, trip_id=trip)
        other_day = edits.create_stop("2026-12-03", name="Walk", client=fake, trip_id=trip)
        assert (first["props"]["Order"], second["props"]["Order"], other_day["props"]["Order"]) == (1, 2, 1)

    def test_a_stop_linked_to_a_place_takes_its_name_kind_and_booking(self, trip, fake):
        place = edits.add_place("Le Comptoir", kind="Restaurants", address="9 Carrefour de l'Odéon", lat=48.85, lon=2.339,
                                notes="Reserve", client=fake, trip_id=trip)
        stop = edits.create_stop("2026-12-03", place_id=place["id"], client=fake, trip_id=trip)
        assert stop["props"]["Stop"] == "Le Comptoir" and stop["props"]["Kind"] == "Eat"
        assert stop["props"]["Place"] == [place["id"]]

    def test_a_place_is_written_with_its_pin_type_and_status(self, trip, fake):
        place = edits.add_place("Le Comptoir", kind="Restaurants", address="9 Carrefour de l'Odéon", lat="48.85", lon="2.339",
                                client=fake, trip_id=trip)
        props = place["props"]
        assert props["Name"] == "Le Comptoir" and props["Type"] == "Restaurants" and props["Status"] == "Want to go"
        assert (props["Location"]["lat"], props["Location"]["lon"]) == (48.85, 2.339)

    def test_a_place_with_no_type_is_other_and_the_plan_says_the_app_added_it(self, trip, fake):
        place = edits.add_place("Corner shop", client=fake, trip_id=trip)
        assert place["props"]["Type"] == "Other"
        conn = trip_db.connect()
        try:
            assert place["id"] in json.loads(conn.execute("SELECT value FROM settings WHERE key = ?",
                                                          (scope.setting_key("created_places", trip),)).fetchone()[0])
        finally:
            conn.close()

    @pytest.mark.parametrize("call,word", [
        (lambda: edits.create_stop("not-a-day", name="x"), "YYYY-MM-DD"),
        (lambda: edits.create_stop("2026-12-02"), "name"),
        (lambda: edits.create_stop("2026-12-02", name="x", kind="Party"), "kind is one of"),
        (lambda: edits.create_stop("2026-12-02", name="x", clock="25:00"), "HH:MM"),
        (lambda: edits.create_stop("2026-12-02", name="x" * 201), "200"),
        (lambda: edits.create_stop("2026-12-02", place_id="nope"), "no such place"),
        (lambda: edits.add_place(""), "name"),
        (lambda: edits.add_place("x", kind="Spaceport"), "type is one of"),
        (lambda: edits.add_place("x", lat=48.8), "latitude and a longitude"),
        (lambda: edits.add_place("x", lat="north", lon=2), "two numbers"),
        (lambda: edits.add_place("x", lat=91, lon=2), "from -90 to 90"),
    ])
    def test_a_request_that_is_wrong_says_what_to_change(self, trip, fake, call, word):
        with pytest.raises(edits.EditRefused) as err:
            call()
        assert word in str(err.value)

    def test_a_place_of_another_trip_is_never_linked(self, trip, fake):
        other = creation.create(fake, {**REQUEST, "name": "Rome", "timezone": "Europe/Rome"})["id"]
        elsewhere = edits.add_place("Colosseum", client=fake, trip_id=other)
        with pytest.raises(edits.EditRefused) as err:
            edits.create_stop("2026-12-02", place_id=elsewhere["id"], client=fake, trip_id=trip)
        assert "no such place" in str(err.value)

    def test_what_the_app_added_it_may_take_back_and_nothing_else(self, trip, fake):
        stop = edits.create_stop("2026-12-02", name="Louvre", client=fake, trip_id=trip)
        place = edits.add_place("Le Comptoir", client=fake, trip_id=trip)
        edits.remove_added_stop(stop["id"], client=fake, trip_id=trip)
        edits.remove_added_place(place["id"], client=fake, trip_id=trip)
        assert fake.pages[stop["id"]]["in_trash"] and fake.pages[place["id"]]["in_trash"]
        assert plan.build(TODAY, trip_id=trip)["counts"]["stops"] == 0
        with pytest.raises(edits.EditRefused):
            edits.remove_added_place("something-the-owner-made", client=fake, trip_id=trip)

    def test_removing_a_place_leaves_the_stops_that_use_it(self, trip, fake):
        place = edits.add_place("Le Comptoir", client=fake, trip_id=trip)
        stop = edits.create_stop("2026-12-03", place_id=place["id"], client=fake, trip_id=trip)
        edits.remove_added_place(place["id"], client=fake, trip_id=trip)
        assert not fake.pages[stop["id"]]["in_trash"]

    def test_the_routes_add_and_take_back(self, client, trip, fake):
        r = client.post("/api/trip/places", params={"trip": trip}, json={"name": "Le Comptoir", "kind": "Restaurants", "lat": 48.85, "lon": 2.34})
        assert r.status_code == 200 and r.json()["props"]["Name"] == "Le Comptoir"
        s = client.post("/api/trip/stops", params={"trip": trip}, json={"day": "2026-12-02", "name": "Walk", "kind": "Do"})
        assert s.status_code == 200 and s.json()["props"]["Stop"] == "Walk"
        assert client.delete("/api/trip/stops/{}".format(s.json()["id"]), params={"trip": trip}).status_code == 200
        assert client.delete("/api/trip/places/{}".format(r.json()["id"]), params={"trip": trip}).status_code == 200
        assert client.post("/api/trip/places", params={"trip": trip}, json={"kind": "Cafés"}).status_code == 400
        assert client.post("/api/trip/places", params={"trip": trip}, json={"name": "x", "kind": "Spaceport"}).status_code == 400
        assert client.post("/api/trip/stops", params={"trip": trip}, json={"day": "2026-12-02"}).status_code == 400
        assert client.delete("/api/trip/places/not-ours", params={"trip": trip}).status_code == 400


# ── Changing a trip ──────────────────────────────────────────────────────────

class TestChangingATrip:
    def day_rows(self, fake, trip_id):
        conn = trip_db.connect()
        try:
            state = creation.record(conn, trip_id)
        finally:
            conn.close()
        source = state["ids"]["databases"]["days"]["data_source_id"]
        return sorted(t for t in fake.page_titles(source))

    def test_a_rename_is_written_to_the_row_and_kept(self, trip, fake):
        out = creation.update(fake, trip, {"name": "Paris and Rome"})
        assert out["changed"] == ["name"] and row(trip)["name"] == "Paris and Rome"
        assert fake.pages[trip]["properties"]["Name"]["title"][0]["plain_text"] == "Paris and Rome"

    def test_language_and_temperatures_go_back_to_what_the_country_says(self, trip, fake):
        creation.update(fake, trip, {"country": "FR"})
        before = plan.build(TODAY, trip_id=trip)["config"]
        assert (before["language"], before["units"]) == ("French", "metric")
        creation.update(fake, trip, {"language": "Italian", "units": "imperial"})
        now = plan.build(TODAY, trip_id=trip)["config"]
        assert (now["language"], now["units"]) == ("Italian", "imperial")
        creation.update(fake, trip, {"language": "", "units": ""})
        props = fake.pages[trip]["properties"]
        assert props["Units"]["select"] is None and props["Language"]["rich_text"] == []
        now = plan.build(TODAY, trip_id=trip)["config"]
        assert (now["language"], now["units"]) == (before["language"], before["units"])

    def test_a_new_zone_currency_and_pin_are_written_and_the_plan_reads_them_at_once(self, trip, fake):
        creation.update(fake, trip, {"timezone": "Europe/Rome", "currency": "eur",
                                     "home": {"lat": 41.9, "lon": 12.5, "label": "Trastevere"}})
        r = row(trip)
        assert (r["timezone"], r["currency"], r["home_lat"], r["home_lon"], r["home_label"]) == \
            ("Europe/Rome", "EUR", 41.9, 12.5, "Trastevere")
        config = plan.build(TODAY, trip_id=trip)["config"]
        assert config["timezone"] == "Europe/Rome" and (config["home"]["lat"], config["home"]["lon"]) == (41.9, 12.5)

    def test_longer_dates_add_day_rows_and_shorter_ones_trash_only_the_days_that_left(self, trip, fake):
        assert len(self.day_rows(fake, trip)) == 4
        stop = edits.create_stop("2026-12-04", name="Last night", client=fake, trip_id=trip)
        out = creation.update(fake, trip, {"start": "2026-12-01", "end": "2026-12-06"})
        assert out["days"] == {"added": 2, "removed": 0, "kept": []} and len(self.day_rows(fake, trip)) == 6
        out = creation.update(fake, trip, {"start": "2026-12-02", "end": "2026-12-03"})
        assert out["days"] == {"added": 0, "removed": 4, "kept": []} and len(self.day_rows(fake, trip)) == 2
        assert not fake.pages[stop["id"]]["in_trash"]                       # a stop is never deleted by a change of dates
        assert (row(trip)["start_date"], row(trip)["end_date"]) == ("2026-12-02", "2026-12-03")

    def test_changing_only_one_end_keeps_the_other(self, trip, fake):
        creation.update(fake, trip, {"end": "2026-12-05"})
        assert (row(trip)["start_date"], row(trip)["end_date"]) == ("2026-12-01", "2026-12-05")

    @pytest.mark.parametrize("changes,word", [
        ({}, "Nothing"), ({"name": ""}, "name"), ({"timezone": "Mars/Olympus"}, "not a time zone"),
        ({"currency": "euros"}, "three-letter"), ({"home": {"lat": 1}}, "home base"),
        ({"start": "2026-12-09", "end": "2026-12-01"}, "ends before"), ({"id": "x"}, "cannot be changed"),
        ({"start": "soon"}, "start date"),
    ])
    def test_a_change_that_is_wrong_says_what_to_change(self, trip, fake, changes, word):
        with pytest.raises(creation.Invalid) as err:
            creation.update(fake, trip, changes)
        assert word in str(err.value)

    def test_mexico_city_and_unknown_trips_are_refused(self, trip, fake):
        with pytest.raises(creation.Invalid):
            creation.update(fake, scope.DEFAULT_TRIP_ID, {"name": "Mexico"})
        with pytest.raises(LookupError):
            creation.update(fake, "nope", {"name": "x"})

    def test_a_trip_still_being_set_up_is_not_changed(self, fake, monkeypatch):
        monkeypatch.setattr(creation, "BACKGROUND", False)
        fake.fail(r"POST /databases", skip=1)
        made = creation.create(fake, REQUEST)
        with pytest.raises(creation.Invalid) as err:
            creation.update(fake, made["id"], {"name": "x"})
        assert "still being set up" in str(err.value)

    def test_the_route_answers_400_404_and_502(self, client, trip, fake):
        assert client.patch("/api/trip/trips/{}".format(trip), json={"name": "Rome"}).status_code == 200
        assert client.patch("/api/trip/trips/{}".format(trip), json={"timezone": "nope"}).status_code == 400
        assert client.patch("/api/trip/trips/nope", json={"name": "x"}).status_code == 404
        assert client.patch("/api/trip/trips/{}".format(scope.DEFAULT_TRIP_ID), json={"name": "x"}).status_code == 400
        fake.fail(r"PATCH /pages", status=403, message="no edit access")
        r = client.patch("/api/trip/trips/{}".format(trip), json={"name": "Again"})
        assert r.status_code == 502 and "no edit access" in r.json()["detail"]


# ── The web's lists are the template's ───────────────────────────────────────

class TestTheWebsListsAreTheTemplates:
    """web/src/sections/trip/addOptions.js names the kinds and types the add forms offer; a new one made by
    a typo would be a new option in the owner's Notion, so a test reads the file against the template."""

    @staticmethod
    def _list(name):
        import pathlib
        import re
        text = (pathlib.Path(__file__).resolve().parents[3] / "web/src/sections/trip/addOptions.js").read_text(encoding="utf-8")
        body = re.search(r"export const {} = \[(.*?)\];".format(name), text, re.S).group(1)
        return re.findall(r"'((?:[^'\\]|\\.)*)'", body)

    def test_stop_kinds(self):
        from apps.trip import template
        assert self._list("STOP_KINDS") == template.option_names("itinerary", "Kind") == list(edits.STOP_KINDS)

    def test_place_types(self):
        from apps.trip import template
        assert self._list("PLACE_TYPES") == template.option_names("places", "Type") == list(edits.PLACE_TYPES)
