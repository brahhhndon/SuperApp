"""The guide: what each day is about, what else is near it, the season, crawls.

Places and stops are the trip's own (names, coordinates and times from the
itinerary). Headlines, the season and the crawls are Notion rows in the shapes
read from the trip's databases on 2026-10-18 — a crawl stop's title really is
"1. Handshake Speakeasy", and a Trip day's Warning really does already say
"Early night: the balloon pickup is ~4:30am tomorrow."
"""

import json
from datetime import date

import pytest

from apps.trip import guide, plan
from apps.trip import db as trip_db

TODAY = date(2026, 10, 18)


def place(pid, name, lat, lon, **extra):
    view = {"id": pid, "name": name, "lat": lat, "lon": lon, "type": "Restaurants", "kind": "eat",
            "status": None, "hours": "", "reserve": False, "score": None, "tier": "none",
            "standout": False, "rec": "research", "lists": []}
    view.update(extra)
    return view


# Wednesday Oct 28 in Coyoacán, and what is around it.
ANAHUACALLI = place("anahuacalli", "Museo Anahuacalli", 19.3238, -99.1452, type="Sights & museums", kind="see")
AVELLANEDA = place("avellaneda", "Café Avellaneda", 19.3497, -99.1617, type="Cafés", kind="coffee")
MAGUEY = place("maguey", "Corazón de Maguey", 19.3500, -99.1625)
CASA_AZUL = place("casa-azul", "Museo Frida Kahlo (Casa Azul)", 19.3551, -99.1625, type="Sights & museums", kind="see")
NEAR = {
    "jardin": place("jardin", "Jardín Centenario", 19.3497, -99.1630, type="Parks & plazas", kind="see",
                    tier="worth", score=5.0),
    "los-danzantes": place("los-danzantes", "Los Danzantes", 19.3499, -99.1628, tier="must", score=8.0),
    "tostadas": place("tostadas", "Tostadas Coyoacán", 19.3510, -99.1610, tier="worth", score=6.0),
    "third-eat": place("third-eat", "A third restaurant", 19.3502, -99.1620, tier="worth", score=5.5),
    "far": place("far", "Pujol", 19.4320, -99.1950, tier="must", score=12.0),
    "weak": place("weak", "Unremarked", 19.3498, -99.1619, tier="none", score=1.0),
    "trip": place("trip", "A day trip", 19.3498, -99.1619, type="Day trips", kind="other", tier="must", score=9.0),
    "skipped": place("skipped", "Skipped place", 19.3498, -99.1619, tier="must", score=9.0, status="Skip"),
    "shut-wed": place("shut-wed", "Shut Wednesdays", 19.3498, -99.1619, tier="must", score=9.0,
                      hours="Thu-Tue 13:00-22:00 · Closed: Wed"),
    "friends": place("friends", "All three named it", 19.3495, -99.1615, type="Bars & cantinas", kind="drink",
                     rec="all3", lists=["Avery", "Blake", "Casey"], standout=True),
}
PLACES = {p["id"]: p for p in [ANAHUACALLI, AVELLANEDA, MAGUEY, CASA_AZUL, *NEAR.values()]}


def stop(sid, name, day, starts=None, places=(), booked=False, optional=False):
    return {"id": sid, "name": name, "date": day, "time": "", "starts": starts, "optional": optional,
            "places": [PLACES[p] for p in places],
            "booking": {"status": "booked" if booked else "none-needed"}}


WEDNESDAY = {"date": "2026-10-28", "stops": [
    stop("w1", "Coyoacán center + market, lunch at Corazón de Maguey", "2026-10-28", 780, ["maguey", "avellaneda"]),
    stop("w2", "Museo Anahuacalli", "2026-10-28", 900, ["anahuacalli"]),
]}


class TestAlsoNear:
    def test_well_rated_close_open_and_not_already_planned(self):
        planned = {"maguey", "avellaneda", "anahuacalli"}
        found = guide.also_near(WEDNESDAY, guide.Index(PLACES), planned)
        names = [PLACES[f["place_id"]]["name"] for f in found]
        assert "Pujol" not in names                     # 9 km away
        assert "Unremarked" not in names                # unrated and not a standout
        assert "A day trip" not in names                # the spec leaves day trips out
        assert "Skipped place" not in names             # marked Skip in Notion
        assert "Shut Wednesdays" not in names           # closed the day it would be suggested
        assert names[0] == "Los Danzantes"              # best score, a few meters from lunch
        assert len(found) <= guide.NEAR_LIMIT

    def test_no_more_than_two_of_a_kind(self):
        found = guide.also_near(WEDNESDAY, guide.Index(PLACES), {"maguey", "avellaneda", "anahuacalli"})
        kinds = [PLACES[f["place_id"]]["kind"] for f in found]
        assert kinds.count("eat") == 2
        assert "drink" in kinds                         # a standout, unrated but on all three lists

    def test_says_which_stop_it_is_near_and_how_far(self):
        found = guide.also_near(WEDNESDAY, guide.Index(PLACES), {"maguey", "avellaneda", "anahuacalli"})
        first = found[0]
        assert first["near"].startswith("Coyoacán center")
        assert first["distance_m"] < 100 and first["walk_min"] >= 1


class TestEarlyStart:
    def test_the_balloon_pickup_warns_the_night_before(self):
        sunday = {"date": "2026-10-25", "stops": [stop("b", "Teotihuacán hot-air balloon", "2026-10-25", 270)]}
        assert guide.early_start(sunday) == "Early start tomorrow: Teotihuacán hot-air balloon at 4:30am."

    def test_an_optional_dawn_ride_is_not_an_early_start(self):
        sunday = {"date": "2026-11-01", "stops": [
            stop("r", "Reforma car-free Sunday", "2026-11-01", 480 - 60, optional=True),
            stop("c", "Coyoacán altars", "2026-11-01", 660)]}
        assert guide.early_start(sunday) is None

    def test_follows_the_plan_into_the_day_list(self):
        days = [{"date": "2026-10-24", "stops": []},
                {"date": "2026-10-25", "stops": [stop("b", "Balloon", "2026-10-25", 270)]},
                {"date": "2026-10-27", "stops": [stop("x", "Too early, but not tomorrow", "2026-10-27", 300)]}]
        guide.annotate_days(days, guide.Index({}), set(), {"2026-10-24": {"title": "San Ángel", "warning": ""}})
        assert days[0]["title"] == "San Ángel"
        assert days[0]["warnings"] == ["Early start tomorrow: Balloon at 4:30am."]
        assert days[1]["warnings"] == []                 # the 26th is not in the list: no "tomorrow"

    def test_a_written_warning_is_not_said_twice(self):
        days = [{"date": "2026-10-24", "stops": []},
                {"date": "2026-10-25", "stops": [stop("b", "Balloon", "2026-10-25", 270)]}]
        written = {"2026-10-24": {"title": "", "warning": "Early night: the balloon pickup is ~4:30am tomorrow."}}
        guide.annotate_days(days, guide.Index({}), set(), written)
        assert days[0]["warnings"] == ["Early night: the balloon pickup is ~4:30am tomorrow."]


def row(rid, props):
    return {"id": rid, "url": "https://www.notion.so/" + rid, "props": props}


class TestTripDays:
    def test_by_date_on_the_trips_clock(self):
        rows = [row("d1", {"Day": "Sun Oct 25", "Date": {"start": "2026-10-25"}, "Headline": "Balloon + Catrinas",
                           "Warning": "Very early start.", "Día de Muertos day": True})]
        assert guide.trip_days(rows) == {"2026-10-25": {
            "title": "Balloon + Catrinas", "warning": "Very early start.", "muertos": True, "weather": None,
            "notes": {"bookings": "", "events": "", "closures": "", "calendar": ""}}}

    def test_the_weather_and_the_notes_under_the_warning(self):
        rows = [row("d1", {"Date": {"start": "2026-10-31"}, "High (°F)": 71, "Low (°F)": 52,
                           "Rain chance (%)": 62, "Forecast": "Afternoon showers (AccuWeather)",
                           "Sunrise / sunset": "06:37 / 18:03 (calc.)",
                           "Bookings": "Ballet Folklórico 19:00", "Closures": "None announced",
                           "Calendar": "", "Events": "Gran Desfile 14:00"})]
        own = guide.trip_days(rows)["2026-10-31"]
        assert own["weather"] == {"high": 71, "low": 52, "rain": 62, "forecast": "Afternoon showers (AccuWeather)",
                                  "sunrise": "06:37", "sunset": "18:03", "sun_calc": True}
        days = [{"date": "2026-10-31", "stops": []}]
        guide.annotate_days(days, guide.Index({}), set(), {"2026-10-31": own})
        # "None announced" is nothing to show.
        assert days[0]["notes"] == {"bookings": "Ballet Folklórico 19:00", "events": "Gran Desfile 14:00"}


class TestSeason:
    ROWS = [
        row("e1", {"Event": "Ballet Folklórico on the lake", "When": "Sat Oct 31", "Time": "7pm",
                   "Date": {"start": "2026-11-01T01:00:00.000Z"}, "Status": "Booked", "Can't miss": True,
                   "Itinerary": ["bf"], "Order": 9}),
        row("e2", {"Event": "Cempasúchil flower festival", "When": "Through Nov 1", "Order": 1,
                   "Date": {"start": "2026-10-01", "end": "2026-11-01"}, "Status": "Optional",
                   "Place": ["maguey", "gone-place"]}),
        row("e3", {"Event": "Mixquic vigil", "Status": "Skipped", "Order": 12,
                   "Date": {"start": "2026-10-31", "end": "2026-11-02"}}),
    ]

    def test_notions_status_order_and_cant_miss(self):
        ballet = stop("bf", "Ballet Folklórico", "2026-10-31", 1140, booked=True)
        season = guide.muertos(self.ROWS, [ballet], guide.Index(PLACES), TODAY)
        assert [e["name"] for e in season] == ["Cempasúchil flower festival", "Ballet Folklórico on the lake",
                                                "Mixquic vigil"]
        first, ballet_row, mixquic = season
        # 01:00 UTC on Nov 1 is 7pm on Oct 31 in Mexico City.
        assert (ballet_row["from"], ballet_row["minute"], ballet_row["state"], ballet_row["big"]) == (
            "2026-10-31", 1140, "booked", True)
        assert ballet_row["stop"]["id"] == "bf"
        assert first["on_now"] is True and first["to"] == "2026-11-01"
        assert first["place_ids"] == ["maguey"]          # a relation to a place not synced is dropped
        assert mixquic["state"] == "skipped"

    def test_the_2026_status_and_what_the_research_found(self):
        rows = [row("e1", {"Event": "Alumbrada", "2026 status": "Sources conflict", "Cost": "Free",
                           "Best time": "Night of Nov 2", "Sources": "UnoTV Oct 21, 2026",
                           "Verified": {"start": "2026-10-22"}, "Getting there": "Uber ~55 min"}),
                row("e2", {"Event": "Noche de Museos", "2026 status": "Not announced yet"})]
        a, b = guide.muertos(rows, [], guide.Index(PLACES), TODAY)
        assert (a["status_2026"], a["cost"], a["best_time"], a["verified"]) == (
            "conflict", "Free", "Night of Nov 2", "2026-10-22")
        assert (b["status_2026"], b["cost"], b["verified"]) == ("unannounced", "", None)


class TestCrawls:
    def test_in_order_by_step_named_by_their_place(self):
        crawls = [row("c2", {"Name": "Late-night taco run", "Order": 4, "When": "After a show"}),
                  row("c1", {"Name": "Coyoacán", "Order": 1, "Emoji": "🌮", "When": "An afternoon"})]
        stops = [row("s2", {"Stop": "2. Café Avellaneda", "Crawl": ["c1"], "Place": ["avellaneda"], "Step": 2,
                            "Tip": "tiny roaster"}),
                 row("s1", {"Stop": "1. Corazón de Maguey", "Crawl": ["c1"], "Place": ["maguey"], "Step": 1,
                            "Tip": "mezcal"}),
                 row("s3", {"Stop": "3. Somewhere unsynced", "Crawl": ["c1"], "Place": ["nope"], "Step": 3, "Tip": "?"})]
        routes = guide.crawls(crawls, stops, guide.Index(PLACES))
        assert [c["name"] for c in routes] == ["Coyoacán", "Late-night taco run"]
        assert [(s["name"], s["place_id"]) for s in routes[0]["stops"]] == [
            ("Corazón de Maguey", "maguey"), ("Café Avellaneda", "avellaneda"), ("Somewhere unsynced", None)]
        assert routes[1]["stops"] == []


class TestWorthBooking:
    def test_the_specs_rules(self):
        places = {
            "a": place("a", "Quintonil", 19.43, -99.19, reserve=True, tier="must", score=11.0),
            "b": place("b", "In the plan", 19.43, -99.19, reserve=True, tier="must", score=12.0),
            "c": place("c", "Walk-in only", 19.43, -99.19, reserve=True, tier="must", score=10.0,
                       how_to_book="Walk-in only; a line forms."),
            "d": place("d", "A museum", 19.43, -99.19, reserve=True, tier="must", score=10.0, type="Sights & museums"),
            "e": place("e", "Been there", 19.43, -99.19, reserve=True, tier="must", score=10.0, status="Been"),
            "f": place("f", "Gaba", 19.41, -99.17, tier="worth", score=5.0, type="Bars & cantinas",
                       how_to_book="Reserve on OpenTable."),
            "g": place("g", "If nearby", 19.41, -99.17, reserve=True, tier="nearby", score=3.0),
        }
        assert guide.worth_booking(guide.Index(places), {"b"}) == ["a", "f"]

    def test_the_researched_walk_in_column_wins_over_the_guess(self):
        places = {
            # How to book reads as reservable, but the research says walk-in only.
            "a": place("a", "Tlecān", 19.41, -99.16, reserve=True, tier="must", score=12.0,
                       how_to_book="Reserve on OpenTable.", walk_in="Walk-in only"),
            # Nothing in How to book or Reserve, but the research says book ahead.
            "b": place("b", "Kaito", 19.42, -99.17, tier="worth", score=5.0, type="Bars & cantinas",
                       walk_in="Book ahead"),
            # Takes both: still worth booking, after the book-ahead ones.
            "c": place("c", "Limantour", 19.42, -99.16, tier="must", score=9.0, type="Bars & cantinas",
                       walk_in="Either"),
            # Unchecked (None, as "Unknown" arrives): the old rule decides.
            "d": place("d", "Quintonil", 19.43, -99.19, reserve=True, tier="must", score=11.0),
            "e": place("e", "No sign", 19.43, -99.19, tier="must", score=11.0),
        }
        assert guide.worth_booking(guide.Index(places), set()) == ["b", "d", "c"]


class TestInThePlanPayload:
    @pytest.fixture
    def snapshot(self, tmp_path, monkeypatch):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        conn = trip_db.connect()
        rows = [
            ("places", "maguey", {"Name": "Corazón de Maguey", "Type": "Restaurants",
                                  "Location": {"lat": 19.35, "lon": -99.1625}}),
            ("places", "danzantes", {"Name": "Los Danzantes", "Type": "Restaurants", "Priority": "🥇 Must",
                                     "Score": 8, "Reserve": True, "Location": {"lat": 19.3499, "lon": -99.1628}}),
            ("itinerary", "w1", {"Stop": "Lunch at Corazón de Maguey", "Place": ["maguey"],
                                 "Date": {"start": "2026-10-28T19:00:00.000Z"}}),
            ("itinerary", "b1", {"Stop": "Teotihuacán hot-air balloon", "Booking": "Booked",
                                 "Date": {"start": "2026-10-29T10:30:00.000Z"}}),
            ("days", "d1", {"Day": "Wed Oct 28", "Date": {"start": "2026-10-28"}, "Headline": "Coyoacán + Em's counter",
                            "Warning": ""}),
            ("crawls", "c1", {"Name": "Coyoacán", "Order": 1}),
            ("crawl_stops", "s1", {"Stop": "1. Los Danzantes", "Crawl": ["c1"], "Place": ["danzantes"], "Step": 1}),
        ]
        for source, pid, props in rows:
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, NULL, NULL, ?)", (source, pid, json.dumps(props)))
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                     "VALUES ('2026-10-18T10:00:00Z', 1, 'Mexico City', '[]')")
        conn.commit()
        conn.close()

    def test_days_carry_title_warnings_and_suggestions(self, snapshot):
        payload = plan.build(TODAY)
        wednesday = next(d for d in payload["days"] if d["date"] == "2026-10-28")
        assert wednesday["title"] == "Coyoacán + Em's counter"
        # 10:30 UTC is 4:30am in Mexico City, and Wednesday has no Warning of its own.
        assert wednesday["warnings"] == ["Early start tomorrow: Teotihuacán hot-air balloon at 4:30am."]
        assert [f["place_id"] for f in wednesday["also_near"]] == ["danzantes"]
        assert payload["guide"]["place_index"]["danzantes"]["tier"] == "must"
        assert payload["guide"]["worth_booking"] == ["danzantes"]
        assert payload["guide"]["crawls"][0]["stops"][0]["name"] == "Los Danzantes"

    def test_places_carry_their_rating_and_friends(self, snapshot):
        payload = plan.build(TODAY)
        maguey = payload["days"][0]["stops"][0]["places"][0]
        assert (maguey["tier"], maguey["rec"], maguey["kind"]) == ("none", "research", "eat")
