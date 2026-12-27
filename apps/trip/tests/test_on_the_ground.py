"""The trip as it stood on 2026-10-15, after the bookings landed.

Every note, time and confirmation here is copied from the itinerary that day.
What is under test is what a phone needs once the planning turns into going:
a request is not a lapse, a deadline buried in a note is found, the day reads
in clock order, and "near me, open now" is honest about what it knows.
"""

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import booking, digest, hours, nearby, plan, reminders, when
from apps.trip import db as trip_db
from apps.trip.routes import api_router

TODAY = date(2026, 10, 15)

EM_NOTES = ("Michelin ★ + LatAm 50 Best. Chef Lucho Martínez, Veracruz-rooted tasting menu at the "
            "open-kitchen counter. Just reopened at Ámsterdam 76, a few minutes' walk from home. "
            "RECONFIRM 48h ahead (by Mon Oct 26): +52 55 5010 2030 / reservas@em.example. "
            "Replaces the Pujol/Quintonil splurge (both sold out).")
ROSETTA_NOTES = ("Michelin ★, World's 50 Best. Lunch in the mansion dining room (Thu dinner was sold "
                 "out). Cancel 24h ahead if plans change. Grab a guava roll at Panadería Rosetta nearby.")
SARTORIA_COST = "MX$500 pp charge for a no-show or canceling <24h"


class TestARequestIsNotALapse:
    def test_requested_on_whatsapp_is_pending_not_past_its_window(self):
        window = booking.read_window("Reservations strongly advised; book 1–2+ weeks ahead for weekends.")
        result = booking.check("To book", date(2026, 10, 24), window, TODAY,
                               "Requested on WhatsApp Oct 15 for 2 at ~6:30pm. Awaiting reply.")
        assert result.status == "pending"
        assert "waiting" in result.detail

    def test_nothing_in_confirmation_is_still_late(self):
        window = booking.read_window("book 1–2+ weeks ahead for weekends")
        assert booking.check("To book", date(2026, 10, 24), window, TODAY, "").status == "late"

    def test_booked_wins_over_a_note_in_confirmation(self):
        assert booking.check("Booked", date(2026, 10, 27), booking.Window(None, None), TODAY,
                             "OpenTable #51831, 2 at the bar counter").status == "booked"


class TestDeadlinesInNotes:
    def test_ems_reconfirmation(self):
        found = reminders.extract({"id": "em", "name": "Em", "date": "2026-10-28", "notes": EM_NOTES}, 2026)
        assert [(r["date"], r["text"][:30]) for r in found] == [("2026-10-26", "RECONFIRM 48h ahead (by Mon Oc")]

    def test_conditional_terms_are_not_tasks(self):
        """'Cancel 24h ahead if plans change' is a rule, not a deadline."""
        assert reminders.extract({"id": "r", "name": "Rosetta", "notes": ROSETTA_NOTES,
                                  "cost": "No deposit"}, 2026) == []
        assert reminders.extract({"id": "s", "name": "Sartoria", "cost": SARTORIA_COST}, 2026) == []

    def test_days_left_and_past_deadlines_dropped(self):
        stops = [{"id": "em", "name": "Em", "date": "2026-10-28", "notes": EM_NOTES}]
        assert reminders.collect(stops, TODAY)[0]["days_left"] == 11
        assert reminders.collect(stops, date(2026, 10, 27)) == []

    def test_said_the_day_before_and_on_the_day(self):
        p = {"synced": True, "trip": {"name": "Mexico City", "start": "2026-10-23", "end": "2026-11-02"},
             "to_book": [], "reminders": [{"stop": "Em", "text": "RECONFIRM 48h ahead (by Mon Oct 26)",
                                           "days_left": 1, "date": "2026-10-26"}]}
        title, body = digest.compose(p, date(2026, 10, 25))
        assert body.startswith("Tomorrow Em: RECONFIRM 48h ahead")
        p["reminders"][0]["days_left"] = 5
        assert digest.compose(p, date(2026, 10, 21)) is None


def _stop(name, time, order):
    window, exact = hours.stop_window(time)
    return {"name": name, "date": "2026-10-27", "time": time, "order": order,
            "starts": window[0] if window else None}


class TestTheDayInNotionsOrder:
    """Sorted by clock time from Oct 18 while Order lagged the bookings; Order
    was fixed in Notion on 2026-10-22 and the app guide says to sort by it."""

    def test_tuesday_as_now_written_in_notion(self):
        """Rosetta lunch at 14:45 is order 3 now, Baltra at 19:30 order 5."""
        tuesday = [_stop("Chapultepec Castle at opening", "9:00", 1),
                   _stop("Museo Nacional de Antropología", "11:00", 2),
                   _stop("Contramar", "~2pm", 4),
                   _stop("Baltra Bar", "19:30", 5),
                   _stop("Lunch at Restaurante Rosetta", "14:45", 3)]
        names = [s["name"] for s in plan.in_order(tuesday)]
        assert names == ["Chapultepec Castle at opening", "Museo Nacional de Antropología",
                         "Lunch at Restaurante Rosetta", "Contramar", "Baltra Bar"]

    def test_an_untimed_stop_stays_where_order_puts_it(self):
        friday = [_stop("Lucha libre", "20:30", 5), _stop("Tacos at Taquería Orinoco", "After", 6),
                  _stop("Mariscos Mi Compa Chava", "12:00", 4), _stop("Nightcap", "Late", 7)]
        assert [s["name"] for s in plan.in_order(friday)] == [
            "Mariscos Mi Compa Chava", "Lucha libre", "Tacos at Taquería Orinoco", "Nightcap"]


class TestClosingTime:
    def test_minutes_left_including_last_nights_hours(self):
        bijou = hours.parse("Tue-Sat 19:00-02:00 · Closed: Sun; Mon")
        assert hours.minutes_left(bijou, date(2026, 10, 23), 23 * 60) == 180
        # 01:30 on Saturday is Friday's night.
        assert hours.minutes_left(bijou, date(2026, 10, 24), 90) == 30
        assert hours.minutes_left(bijou, date(2026, 10, 25), 20 * 60) is None

    def test_nothing_claimed_for_a_conflicting_note(self):
        assert hours.minutes_left(hours.parse("Sources conflict. Mon-Sat 13:00-23:00"),
                                  date(2026, 10, 27), 14 * 60) is None


# ── Near me ──────────────────────────────────────────────────────────────────

HOME = (19.4128, -99.1718)      # Parque México, Condesa


def _place(pid, name, lat, lon, **props):
    return pid, {"Name": name, "Location": {"lat": lat, "lon": lon, "name": name, "address": None,
                                            "google_place_id": props.pop("place_id", None)},
                 **props}


PLACES = [
    _place("p1", "Bijou Drinkery Room", 19.4135, -99.1702, Type="Bars & cantinas",
           Hours="Tue-Sat 19:00-02:00 · Closed: Sun; Mon", Priority="🥈 Worth it",
           Blake="My favorite speakeasy in the city."),
    _place("p2", "Molino El Pujol", 19.4130, -99.1690, Type="Tacos & street food",
           Hours="Daily 08:00-18:00", Priority="🥇 Must"),
    _place("p3", "Tacos Los Caramelos", 19.4120, -99.1740, Type="Tacos & street food",
           Avery="My top taco pick.", place_id="ChIJcaramelos"),
    _place("p4", "Somewhere skipped", 19.4129, -99.1717, Type="Restaurants", Status="Skip"),
    _place("p5", "Far away", 19.3500, -99.1600, Type="Restaurants", Hours="Daily 08:00-23:00"),
    _place("p6", "Rounded", 19.41, -99.17, Type="Cafés"),
]


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    conn = trip_db.connect()
    for pid, props in PLACES:
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('places', ?, NULL, NULL, ?)",
                     (pid, json.dumps(props, ensure_ascii=False)))
    conn.commit()
    conn.close()


FRIDAY = date(2026, 10, 23)


class TestNearMe:
    def test_a_skipped_place_never_comes_up(self, snapshot):
        names = [p["name"] for p in nearby.search(*HOME, FRIDAY, 20 * 60)["places"]]
        assert "Somewhere skipped" not in names

    def test_open_now_at_the_phones_time(self, snapshot):
        found = {p["name"]: p for p in nearby.search(*HOME, FRIDAY, 20 * 60)["places"]}
        assert found["Bijou Drinkery Room"]["open"]["status"] == "open"
        assert found["Molino El Pujol"]["open"]["status"] == "outside"
        # No hours recorded is unknown, never open.
        assert found["Tacos Los Caramelos"]["open"]["status"] == "unknown"

    def test_open_only_drops_everything_it_cannot_vouch_for(self, snapshot):
        names = [p["name"] for p in nearby.search(*HOME, FRIDAY, 20 * 60, open_only=True)["places"]]
        assert "Tacos Los Caramelos" not in names
        assert "Bijou Drinkery Room" in names

    def test_closing_soon(self, snapshot):
        pujol = next(p for p in nearby.search(*HOME, FRIDAY, 17 * 60 + 30)["places"]
                     if p["name"] == "Molino El Pujol")
        assert pujol["open"]["minutes_left"] == 30 and pujol["open"]["closing_soon"]

    def test_a_place_known_to_be_shut_sinks_whatever_its_rating(self, snapshot):
        """23:15: Molino El Pujol is a Must, three minutes away, and shut."""
        order = [p["name"] for p in nearby.search(*HOME, FRIDAY, 23 * 60 + 15, kind="eat")["places"]]
        assert order[-1] == "Molino El Pujol"

    def test_kind_filters_by_the_trips_own_types(self, snapshot):
        names = {p["name"] for p in nearby.search(*HOME, FRIDAY, 13 * 60, kind="drink")["places"]}
        assert names == {"Bijou Drinkery Room"}

    def test_the_leads_pick_outranks_a_must_nobody_named(self, snapshot):
        """Caramelos is Avery's top taco pick; Molino El Pujol is a Michelin
        Must with no friend behind it, a minute further. Avery wins."""
        order = [p["name"] for p in nearby.search(*HOME, FRIDAY, 13 * 60, kind="eat")["places"]]
        assert order.index("Tacos Los Caramelos") < order.index("Molino El Pujol")

    def test_the_radius_widens_rather_than_coming_back_nearly_empty(self, snapshot):
        result = nearby.search(*HOME, FRIDAY, 13 * 60, radius_m=100)
        assert result["radius_m"] > 100
        assert result["count"] >= 4

    def test_friends_notes_and_the_place_id_come_with_it(self, snapshot):
        found = {p["name"]: p for p in nearby.search(*HOME, FRIDAY, 13 * 60)["places"]}
        assert found["Bijou Drinkery Room"]["friends"] == [{"who": "Blake", "said": "My favorite speakeasy in the city."}]
        assert found["Tacos Los Caramelos"]["google_place_id"] == "ChIJcaramelos"

    def test_coordinates_rounded_to_a_kilometer_are_flagged(self, snapshot):
        found = {p["name"]: p for p in nearby.search(*HOME, FRIDAY, 13 * 60)["places"]}
        assert found["Rounded"]["approximate"] is True
        assert found["Bijou Drinkery Room"]["approximate"] is False

    def test_walking_estimate(self):
        assert nearby.distance_m(19.4128, -99.1718, 19.4128, -99.1718) == 0
        # About 1.1 km for 0.01 degrees of latitude.
        assert 1100 < nearby.distance_m(19.40, -99.17, 19.41, -99.17) < 1120


class TestNearbyRoute:
    @pytest.fixture
    def client(self, snapshot):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        return TestClient(app)

    def test_answers(self, client):
        body = client.post("/api/trip/nearby", json={"lat": 19.4128, "lon": -99.1718, "date": "2026-10-23", "minute": 1200}).json()
        assert body["count"] >= 1

    @pytest.mark.parametrize("wrong", [
        {"lat": 91}, {"lon": 200}, {"minute": 1440}, {"kind": "spa"}, {"radius": 5}, {"limit": 0},
        {"date": "2026-13-45"},
    ])
    def test_nonsense_is_a_400_not_a_500(self, client, wrong):
        assert client.post("/api/trip/nearby", json={"lat": 0, "lon": 0, **wrong}).status_code == 400

    def test_a_position_is_never_in_the_address(self, client):
        assert client.get("/api/trip/nearby?lat=19.4128&lon=-99.1718").status_code == 405


class TestATimeInTheDate:
    """Times in the Date column, as Notion actually returns them: in UTC.

    Every value below is copied from the itinerary on 2026-10-16. The first
    version of this read the clock and the day straight off the string, and
    its test passed because it was written with the offset expected rather
    than the one Notion sends — which put every evening stop on the next day.
    """

    @pytest.mark.parametrize("value,expected", [
        # Rosetta lunch, Tue 14:45 in Mexico City.
        ({"start": "2026-10-27T20:45:00.000Z"}, ("2026-10-27", 885, None)),
        # The ballet, Sat 19:00–21:00: Sunday in UTC.
        ({"start": "2026-11-01T01:00:00.000Z", "end": "2026-11-01T03:00:00.000Z"},
         ("2026-10-31", 1140, 1260)),
        # Voraz, Sat 22:00 to midnight.
        ({"start": "2026-11-01T04:00:00.000Z", "end": "2026-11-01T06:00:00.000Z"},
         ("2026-10-31", 1320, 1440)),
        # Em, Wed 21:30: Thursday in UTC.
        ({"start": "2026-10-29T03:30:00.000Z"}, ("2026-10-28", 1290, None)),
        # The flight out leaves JFK at 08:10 New York time — 06:10 in Mexico City.
        ({"start": "2026-10-23T12:10:00.000Z", "end": "2026-10-23T17:45:00.000Z"},
         ("2026-10-23", 370, 705)),
        # The flight home, Mon 08:45.
        ({"start": "2026-11-02T14:45:00.000Z", "end": "2026-11-02T19:56:00.000Z"},
         ("2026-11-02", 525, 836)),
        # An offset written out, and a bare time with Notion's own zone.
        ({"start": "2026-10-27T14:45:00.000-06:00"}, ("2026-10-27", 885, None)),
        ({"start": "2026-10-27T14:45:00", "time_zone": "America/Mexico_City"}, ("2026-10-27", 885, None)),
        # A day is a day.
        ({"start": "2026-10-29", "end": None}, ("2026-10-29", None, None)),
    ])
    def test_converted_to_mexico_city(self, value, expected):
        day, start, end = when.span(value)
        assert (day.isoformat() if day else None, start, end) == expected

    def test_a_bad_zone_setting_falls_back_rather_than_breaking(self, monkeypatch):
        monkeypatch.setenv("TRIP_TIMEZONE", "Mars/Olympus_Mons")
        assert when.span({"start": "2026-10-27T20:45:00.000Z"})[1] == 885

    def test_the_evening_stops_stay_on_their_day_through_the_plan(self, tmp_path, monkeypatch):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        conn = trip_db.connect()
        for pid, name, value in [
            ("s1", "Ballet Folklórico", {"start": "2026-11-01T01:00:00.000Z", "end": "2026-11-01T03:00:00.000Z"}),
            ("s2", "Voraz", {"start": "2026-11-01T04:00:00.000Z", "end": "2026-11-01T06:00:00.000Z"}),
            ("s3", "Gran Desfile de Día de Muertos", {"start": "2026-10-31T20:00:00.000Z"}),
        ]:
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', ?, NULL, NULL, ?)",
                         (pid, json.dumps({"Stop": name, "Order": 1, "Booking": "Booked", "Date": value})))
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                     "VALUES ('2026-10-16T10:00:00Z', 1, 'Mexico City', '[]')")
        conn.commit()
        conn.close()
        [day] = plan.build(TODAY)["days"]
        assert day["date"] == "2026-10-31"
        assert [(s["name"], s["starts"]) for s in day["stops"]] == [
            ("Gran Desfile de Día de Muertos", 840), ("Ballet Folklórico", 1140), ("Voraz", 1320)]


class TestTheMap:
    def test_every_placed_place_with_its_rating_and_days(self, snapshot):
        conn = trip_db.connect()
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', 's1', NULL, NULL, ?)", (json.dumps({
            "Stop": "Nightcap: Bijou", "Booking": "Booked", "Place": ["p1"],
            "Date": {"start": "2026-10-24T03:30:00.000Z"}}),))     # Fri Oct 23, 21:30 in Mexico City
        conn.commit()
        conn.close()
        result = nearby.map_places(FRIDAY, 22 * 60)
        found = {p["name"]: p for p in result["places"]}
        assert "Somewhere skipped" not in found
        bijou = found["Bijou Drinkery Room"]
        assert (bijou["tier"], bijou["kind"], bijou["days"], bijou["booked"], bijou["open"]) == (
            "worth", "drink", ["2026-10-23"], True, "open")
        assert found["Molino El Pujol"]["tier"] == "must"
        assert found["Tacos Los Caramelos"]["friends"] == [{"who": "Avery", "said": "My top taco pick."}]
        assert found["Rounded"]["kind"] == "coffee"

    def test_the_route_refuses_nonsense(self, snapshot):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        client = TestClient(app)
        assert client.get("/api/trip/places?date=2026-10-23&minute=1320").status_code == 200
        assert client.get("/api/trip/places?minute=9999").status_code == 400
        assert client.get("/api/trip/places?date=yesterday").status_code == 400



class TestWhoRecommendedIt:
    @pytest.mark.parametrize("place,group,lists", [
        ({"from": ["Avery", "Blake", "Casey"]}, "all3", ["Avery", "Blake", "Casey"]),
        ({"from": ["Blake", "Avery"]}, "two_lead", ["Avery", "Blake"]),
        ({"from": ["Blake", "Casey"]}, "two", ["Blake", "Casey"]),
        ({"from": ["Avery", "Research"]}, "lead", ["Avery"]),
        ({"from": ["Casey"]}, "one", ["Casey"]),
        ({"from": ["Research"]}, "research", []),
        # A friend's note counts as their recommendation, From or not.
        ({"from": ["Casey"], "friends": [{"who": "Avery", "said": "Go."}]}, "two_lead", ["Avery", "Casey"]),
        ({}, "research", []),
    ])
    def test_groups(self, place, group, lists):
        backing = nearby.endorsement(place)
        assert (backing["group"], backing["lists"]) == (group, lists)

    def test_more_lists_first_and_the_lead_breaks_the_tie(self):
        order = [g for g, _ in nearby.endorsements()]
        assert order.index("all3") < order.index("two_lead") < order.index("two") \
            < order.index("lead") < order.index("one") < order.index("research")

    def test_the_map_carries_it_and_the_leads_word_first(self, snapshot):
        conn = trip_db.connect()
        conn.execute("UPDATE pages SET props = json_set(props, '$.From', json('[\"Blake\", \"Avery\"]'), "
                     "'$.Avery', 'Get the old fashioned.') WHERE id = 'p1'")
        conn.commit()
        conn.close()
        bijou = next(p for p in nearby.map_places(FRIDAY, 22 * 60)["places"] if p["name"] == "Bijou Drinkery Room")
        assert (bijou["rec"], bijou["lists"]) == ("two_lead", ["Avery", "Blake"])
        assert bijou["friends"][0]["who"] == "Avery"
