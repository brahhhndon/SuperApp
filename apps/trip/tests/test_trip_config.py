"""A trip's own settings (2026-11-11): its time zone, home pin, currency, city and meal times
come from its `trips` row (config.py), with Mexico City's as the defaults.

Mexico City's texts and clocks are held byte for byte by test_config_golden.py and
test_golden.py. This is the other half: a second trip, Paris, with its own settings, run
through every consumer, and the resolver's own rules (what an empty column means, what a
missing database means).
"""

from __future__ import annotations

import json
import re
import logging
import os
import shutil
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from apps.trip import alerts, calendar_sync, config, edits, guide, hours, menu, nearby, outside, plan, research, scope, when
from apps.trip import db as trip_db
from core import migrate

MEXICO = scope.DEFAULT_TRIP_ID
PARIS = "bbbbbbbb-1111-2222-3333-444444444444"
TODAY = date(2026, 10, 28)

# Paris keeps CET until the last Sunday of October (Oct 25, 2026 it went back an hour): UTC+1 here.
PARIS_ROW = dict(id=PARIS, name="Paris", kind="planned", timezone="Europe/Paris", home_lat=48.8566, home_lon=2.3522,
                 currency="EUR", city="Paris", local_city="Paris", language="French", fx_quote="USD",
                 meals=json.dumps({"dinner": [20 * 60, 23 * 60]}))


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Mexico City's row as seeded (nothing set) and Paris's, both with a sync and a stop."""
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.delenv("TRIP_TIMEZONE", raising=False)
    trip_db.boot()
    conn = trip_db.connect()
    cols = ", ".join(PARIS_ROW)
    conn.execute("INSERT INTO trips ({}) VALUES ({})".format(cols, ", ".join("?" * len(PARIS_ROW))), list(PARIS_ROW.values()))
    for trip, name, _start in ((MEXICO, "Mexico City", "2026-10-28"), (PARIS, "Paris", "2026-10-28")):
        conn.execute("INSERT INTO syncs (started_at, finished_at, ok, trip_name, itinerary_rows, place_rows, "
                     "missing_properties, requests, changes, trip_id) VALUES ('2026-10-27T09:00:00Z', "
                     "'2026-10-27T09:00:05Z', 1, ?, 1, 1, '[]', 1, '{}', ?)", (name, trip))
        # A stop on the 28th at 23:30 UTC: that evening in Mexico City (17:30), after midnight in Paris (00:30 on the 29th).
        conn.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES ('itinerary', ?, NULL, NULL, ?, ?)",
                     ("stop-" + name[:3], json.dumps({"Stop": "Late dinner", "Date": {"start": "2026-10-28T23:30:00.000Z"},
                                                      "Order": 1, "Place": ["pl-" + name[:3]]}), trip))
        conn.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES ('places', ?, NULL, NULL, ?, ?)",
                     ("pl-" + name[:3], json.dumps({"Name": "Chez Nous", "Type": "Restaurants", "Hours": "Mon-Sun 21:30-23:59"}), trip))
    conn.commit()
    conn.close()
    config.clear_cache()
    return tmp_path


def set_row(**cols):
    conn = trip_db.connect()
    conn.execute("UPDATE trips SET {} WHERE id = ?".format(", ".join(k + " = ?" for k in cols)), [*cols.values(), PARIS])
    conn.commit()
    conn.close()
    config.clear_cache()


# ── What an empty column means ───────────────────────────────────────────────

class TestMexicoCityIsTheDefault:
    def test_its_empty_row_resolves_to_the_constants_the_section_always_used(self, world):
        cfg = config.get()
        assert (cfg.trip_id, cfg.is_default, cfg.name) == (MEXICO, True, "Mexico City")
        assert cfg.timezone == when.DEFAULT_ZONE == "America/Mexico_City"
        assert cfg.home == outside.HOME == (19.43260, -99.13320)
        assert (cfg.city, cfg.local_city, cfg.language) == ("Mexico City", "Ciudad de México", "Spanish")
        assert (cfg.currency, cfg.currency_word, cfg.currency_symbol, cfg.fx_quote) == ("MXN", "pesos", "MX$", "USD")
        assert cfg.fx_rate is None and cfg.meals == {} and cfg.hours_word == "horario"
        assert config.get(MEXICO) == cfg

    def test_trip_timezone_in_the_environment_is_still_its_zone(self, world, monkeypatch):
        monkeypatch.setenv("TRIP_TIMEZONE", "America/Cancun")
        assert config.get().timezone == "America/Cancun" == when.zone_name()
        # And a trip that has no zone of its own gets the same, as it always did.
        set_row(timezone=None)
        assert config.get(PARIS).timezone == "America/Cancun"

    def test_a_blank_setting_is_the_default_not_an_empty_string(self, world, monkeypatch):
        monkeypatch.setenv("TRIP_TIMEZONE", "   ")
        assert config.get().timezone == "America/Mexico_City"

    def test_an_invalid_zone_falls_back_to_mexico_city_with_a_warning(self, world, caplog):
        set_row(timezone="Not/AZone")
        with caplog.at_level(logging.WARNING, logger="trip.when"):
            assert when.zone(PARIS).key == "America/Mexico_City"
        assert "not a time zone" in caplog.text


class TestAnotherTrip:
    def test_its_own_values_are_used(self, world):
        cfg = config.get(PARIS)
        assert (cfg.is_default, cfg.timezone, cfg.home, cfg.currency, cfg.fx_quote) == (False, "Europe/Paris", (48.8566, 2.3522), "EUR", "USD")
        assert (cfg.city, cfg.local_city, cfg.language, cfg.hours_word) == ("Paris", "Paris", "French", "horaires")
        assert (cfg.currency_word, cfg.currency_symbol) == ("euros", "€")
        assert cfg.meals == {"dinner": (1200, 1380)} and cfg.unset == ()

    def test_what_it_leaves_unset_falls_back_to_mexico_citys_and_says_which(self, world, caplog):
        set_row(timezone=None, home_lat=None, home_lon=None, currency=None)
        with caplog.at_level(logging.WARNING, logger="trip.config"):
            cfg = config.get(PARIS)
            config.get(PARIS)
        assert (cfg.timezone, cfg.home, cfg.currency) == ("America/Mexico_City", outside.HOME, "MXN")
        assert cfg.unset == ("timezone", "home", "currency")
        # Once, not on every read.
        assert caplog.text.count("has no timezone, home, currency set") == 1

    def test_wording_that_is_unset_never_names_mexico_city(self, world):
        set_row(city=None, local_city=None, language=None)
        cfg = config.get(PARIS)
        assert (cfg.city, cfg.local_city, cfg.language, cfg.hours_word) == ("Paris", None, None, None)
        assert cfg.calendar_city == "Paris"

    def test_a_currency_it_has_no_word_for_is_its_code(self, world):
        set_row(currency="isk")
        cfg = config.get(PARIS)
        assert (cfg.currency, cfg.currency_word, cfg.currency_symbol) == ("ISK", "ISK", "ISK")

    @pytest.mark.parametrize("meals", ['{"dinner": [1200]}', '{"dinner": "late"}', '{"dinner": [1380, 1200]}', "[1, 2]",
                                       "not json", '{"dinner": [true, 1380]}', '{"": [1, 2]}'])
    def test_a_meal_time_that_is_not_a_window_is_left_out_and_the_defaults_hold(self, world, meals):
        set_row(meals=meals)
        assert config.get(PARIS).meals == {}
        assert hours.stop_window("Dinner", config.get(PARIS).meals) == hours.stop_window("Dinner")

    def test_a_meal_time_set_laid_over_the_table_keeps_its_place_in_the_order(self, world):
        set_row(meals=json.dumps({"Late Afternoon": [15 * 60, 18 * 60], "tapas": [17 * 60, 19 * 60]}))
        meals = config.get(PARIS).meals
        assert hours.stop_window("Late afternoon", meals)[0] == (900, 1080)       # not read as plain "late"
        assert hours.stop_window("Tapas hour", meals)[0] == (1020, 1140)          # a new phrase works
        assert hours.stop_window("Dinner", meals) == hours.stop_window("Dinner")  # the rest untouched

    def test_a_rate_set_by_hand_must_be_positive(self, world):
        set_row(fx_rate=-2)
        assert config.get(PARIS).fx_rate is None
        set_row(fx_rate=1.08)
        assert config.get(PARIS).fx_rate == 1.08


class TestItNeverFailsAndNeverMakesAFile:
    def test_with_no_database_it_is_the_default_and_makes_none(self, tmp_path, monkeypatch):
        target = tmp_path / "nowhere" / "trip.db"
        monkeypatch.setattr(trip_db, "DB_PATH", str(target))
        config.clear_cache()
        assert config.get().timezone == "America/Mexico_City" and config.get(PARIS).timezone == "America/Mexico_City"
        assert when.now().tzinfo is not None
        assert not target.exists() and not target.parent.exists()

    def test_a_database_older_than_the_trips_table_is_the_default(self, tmp_path, monkeypatch):
        target = tmp_path / "old.db"
        sqlite3.connect(str(target)).close()
        monkeypatch.setattr(trip_db, "DB_PATH", str(target))
        config.clear_cache()
        assert config.get().timezone == "America/Mexico_City"

    def test_a_row_is_read_once_and_forgotten_on_request(self, world, monkeypatch):
        assert config.get(PARIS).city == "Paris"
        # Written behind its back: the kept copy answers until it is cleared.
        conn = trip_db.connect()
        conn.execute("UPDATE trips SET city = 'Lyon' WHERE id = ?", (PARIS,))
        conn.commit()
        conn.close()
        assert config.get(PARIS).city == "Paris"
        config.clear_cache()
        assert config.get(PARIS).city == "Lyon"

    def test_a_connection_handed_in_reads_the_row_fresh(self, world):
        assert config.get(PARIS).city == "Paris"
        conn = trip_db.connect()
        conn.execute("UPDATE trips SET city = 'Lyon' WHERE id = ?", (PARIS,))
        conn.commit()
        assert config.get(PARIS, conn).city == "Lyon"
        conn.close()


# ── The clock ────────────────────────────────────────────────────────────────

class TestTheClock:
    def test_a_utc_stamp_is_the_trips_own_day_and_minute(self, world):
        stamp = "2026-10-28T23:30:00.000Z"
        assert when.local(stamp) == (date(2026, 10, 28), 17 * 60 + 30)                    # Mexico City, UTC-6
        assert when.local(stamp, trip_id=PARIS) == (date(2026, 10, 29), 30)               # Paris, UTC+1: after midnight

    def test_a_time_with_no_offset_is_in_the_trips_zone(self, world):
        assert when.local("2026-10-29T19:30:00", trip_id=PARIS) == (date(2026, 10, 29), 19 * 60 + 30)
        assert when.local("2026-10-29T19:30:00") == (date(2026, 10, 29), 19 * 60 + 30)
        # A zone Notion names wins over both: 19:30 in New York (UTC-4) is 00:30 the next day in Paris (UTC+1).
        assert when.local("2026-10-29T19:30:00", "America/New_York", PARIS) == (date(2026, 10, 30), 30)

    def test_span_runs_past_midnight_in_the_trips_zone(self, world):
        value = {"start": "2026-10-28T22:00:00.000Z", "end": "2026-10-28T23:30:00.000Z"}
        assert when.span(value, PARIS) == (date(2026, 10, 28), 23 * 60, 24 * 60 + 30)
        assert when.span(value) == (date(2026, 10, 28), 16 * 60, 17 * 60 + 30)

    def test_now_is_on_the_trips_clock(self, world):
        # Paris's offset today, summer or winter: it was pinned at +1, which holds only until the
        # clocks go forward on Mar 28 (found by scripts/test-in-the-future.sh, Nov 20).
        assert when.now(PARIS).utcoffset() == datetime.now(ZoneInfo("Europe/Paris")).utcoffset()
        assert when.now().utcoffset().total_seconds() == -6 * 3600
        assert when.zone_name(PARIS) == "Europe/Paris"


# ── The plan ─────────────────────────────────────────────────────────────────

class TestThePlan:
    def test_each_trip_reads_its_stop_in_its_own_zone(self, world):
        mexico = plan.build(TODAY, trip_id=MEXICO)
        paris = plan.build(TODAY, trip_id=PARIS)
        assert mexico["trip"]["timezone"] == "America/Mexico_City" and paris["trip"]["timezone"] == "Europe/Paris"
        stop = lambda built: next(s for d in built["days"] for s in d["stops"])  # noqa: E731
        assert (stop(mexico)["date"], stop(mexico)["starts"]) == ("2026-10-28", 17 * 60 + 30)
        assert (stop(paris)["date"], stop(paris)["starts"]) == ("2026-10-29", 30)

    def test_the_stays_pin_is_the_trips_home(self, world):
        conn = trip_db.connect()
        conn.execute("UPDATE syncs SET stay = ?", (json.dumps({"address": "1 Rue X", "note": ""}),))
        conn.commit()
        conn.close()
        paris = plan.build(TODAY, trip_id=PARIS)["trip"]["stay"]
        mexico = plan.build(TODAY, trip_id=MEXICO)["trip"]["stay"]
        assert (paris["lat"], paris["lon"]) == (48.8566, 2.3522) and (mexico["lat"], mexico["lon"]) == outside.HOME

    def test_a_named_meal_is_the_trips_window(self, world):
        # "Dinner" as text (no clock) at a place that opens at 21:30: Mexico City's dinner ends at 22:00,
        # so it overlaps that by half an hour (an hour is needed), where Paris eats later (20:00 to 23:00).
        conn = trip_db.connect()
        for trip in (MEXICO, PARIS):
            conn.execute("UPDATE pages SET props = ? WHERE trip_id = ? AND source = 'itinerary'",
                         (json.dumps({"Stop": "Dinner", "Time": "Dinner", "Date": {"start": "2026-10-28"}, "Order": 1,
                                      "Place": ["pl-" + ("Mex" if trip == MEXICO else "Par")]}), trip))
        conn.commit()
        conn.close()
        mexico = next(s for d in plan.build(TODAY, trip_id=MEXICO)["days"] for s in d["stops"])
        paris = next(s for d in plan.build(TODAY, trip_id=PARIS)["days"] for s in d["stops"])
        assert mexico["open"][0]["status"] != paris["open"][0]["status"]
        assert paris["open"][0]["status"] == "open"


# ── Outside: the weather and the money ───────────────────────────────────────

class TestOutside:
    def _client(self, seen):
        def handler(request):
            seen.append(request)
            if "frankfurter" in str(request.url):
                # A peso is cents of a dollar, a euro a little over one.
                return httpx.Response(200, json={"rate": 0.0543 if "/mxn/" in str(request.url) else 1.08, "date": "2026-10-28"})
            return httpx.Response(200, json={"daily": {"time": ["2026-10-28"], "temperature_2m_max": [60],
                                                       "temperature_2m_min": [50], "precipitation_probability_max": [10]},
                                             "hourly": {"time": ["2026-10-28T09:00"], "temperature_2m": [55],
                                                        "precipitation_probability": [5], "precipitation": [0.0]}})
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_the_forecast_is_asked_for_the_trips_pin_and_zone(self, world):
        seen = []
        outside.forecast(client=self._client(seen), trip_id=PARIS)
        params = dict(seen[0].url.params)
        assert (params["latitude"], params["longitude"], params["timezone"]) == ("48.8566", "2.3522", "Europe/Paris")

    def test_each_trip_keeps_its_own_forecast_and_mexico_citys_keeps_its_old_name(self, world):
        seen = []
        client = self._client(seen)
        outside.forecast(client=client)
        outside.forecast(client=client, trip_id=PARIS)
        outside.forecast(client=client, trip_id=PARIS)          # fresh: no second request
        assert len(seen) == 2
        conn = trip_db.connect()
        keys = sorted(r["key"] for r in conn.execute("SELECT key FROM settings WHERE key LIKE 'weather_%'"))
        conn.close()
        # Paris is metric (no units set, so its country's: °C), kept under the Celsius key (2026-11-14).
        assert keys == ["weather_c:" + PARIS, "weather_f"]
        assert outside.weather_for("2026-10-28", PARIS)["high"] == 60 and outside.weather_for("2026-10-28")["high"] == 60

    def test_the_units_setting_chooses_celsius_or_fahrenheit(self, world):
        """Review 2026-11-13 (#20): New trip and Edit trip ask Celsius or Fahrenheit, and the forecast was always °F."""
        seen = []
        client = self._client(seen)
        set_row(units="metric")
        paris = outside.forecast(client=client, trip_id=PARIS)
        assert dict(seen[-1].url.params)["temperature_unit"] == "celsius"
        assert paris["unit"] == "C" and paris["days"]["2026-10-28"]["summary"].startswith("60°C / 50°C")
        mexico = outside.forecast(client=client)
        assert dict(seen[-1].url.params)["temperature_unit"] == "fahrenheit"
        assert mexico["unit"] == "F" and mexico["days"]["2026-10-28"]["summary"].startswith("60°F / 50°F")

    def test_switching_units_reads_a_fresh_forecast_not_the_other_units_copy(self, world):
        seen = []
        client = self._client(seen)
        set_row(units="metric")
        outside.forecast(client=client, trip_id=PARIS)
        set_row(units="imperial")
        again = outside.forecast(client=client, trip_id=PARIS)
        assert len(seen) == 2 and dict(seen[-1].url.params)["temperature_unit"] == "fahrenheit"
        assert again["unit"] == "F"

    def test_mexico_city_with_no_units_set_stays_in_fahrenheit(self, world):
        assert config.get().units == "imperial"

    def test_the_rate_is_the_trips_currency_to_the_one_prices_are_shown_in(self, world):
        seen = []
        got = outside.rate(client=self._client(seen), trip_id=PARIS)
        assert str(seen[0].url) == "https://api.frankfurter.dev/v2/rate/eur/usd"
        assert (got["base"], got["quote"], got["rate"], got["source"]) == ("EUR", "USD", 1.08, "Frankfurter")

    def test_mexico_city_still_asks_for_pesos_and_refuses_a_wild_peso(self, world):
        seen = []
        client = self._client(seen)
        assert outside.rate(client=client)["base"] == "MXN" and str(seen[0].url).endswith("/rate/mxn/usd")
        wild = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"rate": 18.5, "date": None})))
        with pytest.raises(ValueError, match="MXN→USD rate 18.5 is not credible"):
            outside._fetch_rate(wild)

    def test_a_euro_of_a_few_dollars_is_credible_where_a_peso_of_a_few_is_not(self, world):
        wild = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"rate": 1.4, "date": None})))
        assert outside._fetch_rate(wild, PARIS)["rate"] == 1.4
        with pytest.raises(ValueError):
            outside._fetch_rate(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"rate": 0, "date": None}))), PARIS)

    def test_prices_already_in_the_shown_currency_need_no_feed(self, world):
        set_row(currency="USD")
        seen = []
        got = outside.rate(client=self._client(seen), trip_id=PARIS)
        assert seen == [] and (got["rate"], got["base"], got["quote"]) == (1.0, "USD", "USD")

    def test_a_rate_set_by_hand_is_used_instead_of_the_feed(self, world):
        set_row(fx_rate=1.11)
        seen = []
        got = outside.rate(client=self._client(seen), trip_id=PARIS)
        assert seen == [] and (got["rate"], got["source"]) == (1.11, "Set by hand")


# ── Prompts and searches ─────────────────────────────────────────────────────

class _Research:
    """The search and the model replaced, remembering what they were asked."""

    def __init__(self, monkeypatch):
        self.asked, self.searched = [], []

        def search(query, limit):
            self.searched.append(query)
            return [{"title": "Hours", "url": "https://e.x/h", "snippet": "Opening hours: Mon-Sat 9am-5pm. 31 octobre 2026."}]

        def ask(prompt):
            self.asked.append(prompt)
            return "test", []

        monkeypatch.setattr(research, "SEARCH", search)
        monkeypatch.setattr(research, "FETCH", lambda url: None)
        monkeypatch.setattr(research, "ASK", ask)


class TestPromptsAndSearches:
    def test_the_hours_search_and_prompt_name_the_trips_city_and_language(self, world, monkeypatch):
        r = _Research(monkeypatch)
        research.check_place({"id": "p", "name": "Chez Nous", "hours": "", "zone": None}, [], config.get(PARIS))
        assert r.searched == ['"Chez Nous" Paris horaires', '"Chez Nous" Paris hours']
        assert "opening hours of one place in Paris," in r.asked[0] and "Mexico" not in r.asked[0]

    def test_without_a_local_language_it_searches_in_english_only(self, world, monkeypatch):
        set_row(language=None, local_city=None)
        r = _Research(monkeypatch)
        research.check_place({"id": "p", "name": "Chez Nous", "hours": "", "zone": None}, [], config.get(PARIS))
        assert r.searched == ['"Chez Nous" Paris hours']

    def test_a_trip_given_no_config_is_mexico_city(self, world, monkeypatch):
        r = _Research(monkeypatch)
        research.check_place({"id": "p", "name": "X", "hours": "", "zone": None}, [])
        assert r.searched == ['"X" Ciudad de México horario', '"X" Mexico City hours']
        assert "one place in Mexico City," in r.asked[0]

    def test_the_events_prompt_names_the_trips_city(self, world, monkeypatch):
        r = _Research(monkeypatch)
        research.find_events(date(2026, 10, 23), date(2026, 11, 2), [], config.get(PARIS))
        assert "events in Paris between 2026-10-23" in r.asked[0]

    def test_a_paris_trip_searches_for_paris_events_not_the_muertos_program(self, world, monkeypatch):
        """Review 2026-11-13 (#20): every trip ran Mexico City's Día de Muertos searches."""
        r = _Research(monkeypatch)
        research.find_events(date(2026, 12, 18), date(2026, 12, 23), [], config.get(PARIS))
        assert r.searched and all("Paris" in q for q in r.searched)
        assert not any(re.search(r"(?i)muertos|cdmx|méxico|mexico|dead", q) for q in r.searched)
        assert "December 2026" in r.searched[0]
        assert "events in Paris between 2026-12-18 and 2026-12-23" in r.asked[0] and "Muertos" not in r.asked[0]

    def test_a_city_page_counts_by_the_trips_own_months_not_october(self, world):
        _, keep, _ = research.event_search(date(2026, 12, 18), date(2026, 12, 23), [], config.get(PARIS))
        assert keep("Marché de Noël, 18 December") and keep("Concert le 20 déc. 2026")
        assert not keep("Open daily from 10:00")

    def test_another_mexican_trip_over_november_1_searches_its_own_citys_muertos(self, world, monkeypatch):
        set_row(city="Oaxaca", local_city="Oaxaca de Juárez", country="MX", language="Spanish")
        r = _Research(monkeypatch)
        research.find_events(date(2026, 10, 29), date(2026, 11, 3), [], config.get(PARIS))
        assert r.searched[0] == "Día de Muertos 2026 Oaxaca de Juárez programa de actividades"
        assert not any("CDMX" in q or "Ciudad de México" in q for q in r.searched)

    def test_mexico_city_keeps_its_muertos_searches(self, world, monkeypatch):
        r = _Research(monkeypatch)
        research.find_events(date(2026, 10, 23), date(2026, 11, 2), [])
        assert r.searched[:len(research.EVENT_QUERIES)] == list(research.EVENT_QUERIES)

    @pytest.mark.parametrize("country,start,end,expected", [
        ("MX", "2026-10-29", "2026-11-03", True),
        ("MX", "2026-10-31", "2026-10-31", True),
        ("MX", "2026-11-03", "2026-11-10", False),
        ("MX", "2026-12-28", "2027-01-04", False),
        ("FR", "2026-10-29", "2026-11-03", False),
        (None, "2026-10-29", "2026-11-03", False),
    ])
    def test_when_muertos_is_the_trips(self, world, country, start, end, expected):
        set_row(country=country)
        assert config.get(PARIS).muertos_season(date.fromisoformat(start), date.fromisoformat(end)) is expected

    def test_mexico_city_keeps_muertos_and_the_plan_says_so(self, world):
        assert config.get().muertos_season(date(2026, 10, 23), date(2026, 11, 2)) is True
        assert config.get().muertos_season(None) is True
        conn = trip_db.connect()
        conn.execute("UPDATE trips SET start_date = '2026-10-23', end_date = '2026-11-02'")
        conn.commit()
        conn.close()
        assert plan.build(TODAY, trip_id=MEXICO)["config"]["muertos"] is True
        assert plan.build(TODAY, trip_id=PARIS)["config"]["muertos"] is False
        set_row(country="MX")
        assert plan.build(TODAY, trip_id=PARIS)["config"]["muertos"] is True

    def test_the_plan_names_the_friends_from_the_setting(self, world, monkeypatch):
        monkeypatch.delenv("TRIP_FRIENDS", raising=False)
        assert plan.build(TODAY, trip_id=MEXICO)["config"]["friends"] == ["Avery", "Blake", "Casey"]
        monkeypatch.setenv("TRIP_FRIENDS", "Ines,Ola,Pim")
        assert plan.build(TODAY, trip_id=MEXICO)["config"]["friends"] == ["Ines", "Ola", "Pim"]

    def test_the_hours_candidates_use_the_trips_meal_windows(self, world):
        conn = trip_db.connect()
        conn.execute("UPDATE pages SET props = ? WHERE trip_id = ? AND source = 'itinerary'",
                     (json.dumps({"Stop": "Dinner", "Time": "Dinner", "Date": {"start": "2026-10-28"}, "Order": 1,
                                  "Place": ["pl-Par"]}), PARIS))
        conn.commit()
        found = research.hours_candidates(conn, TODAY, True, PARIS)
        conn.close()
        assert [p["id"] for p, _ in found] == ["pl-Par"]

    def test_the_menu_prompt_names_the_trips_city_and_currency(self, world):
        text = menu.prompt(config.get(PARIS))
        assert "menu in Paris." in text and "the price in euros as a number" in text and "Mexico" not in text and "pesos" not in text
        assert menu.prompt() == menu.PROMPT and "menu in Mexico City." in menu.PROMPT and "in pesos" in menu.PROMPT

    def test_the_menu_is_read_with_the_trips_prompt(self, world, monkeypatch):
        seen = []
        monkeypatch.setattr(menu.llm, "call_gemini_vision", lambda prompt, *a, **k: seen.append(prompt) or ("m", [], False))
        menu.read(b"\xff\xd8\xff", "image/jpeg", config=object(), trip_id=PARIS)
        assert "menu in Paris." in seen[0]


# ── The calendar, the edits, the guide, the map, the jobs ────────────────────

class TestTheRest:
    def test_a_calendar_event_is_in_the_trips_zone_and_city(self, world):
        built = plan.build(TODAY, trip_id=PARIS)
        events = calendar_sync.desired(built, TODAY, PARIS)
        assert events, "the Paris stop must make an event"
        zones = {e["start"]["timeZone"] for e in events.values()}
        assert zones == {"Europe/Paris"}
        assert all(e["location"] == "Chez Nous, Paris" for e in events.values() if e.get("location"))

    def test_the_default_calendar_is_unchanged(self, world):
        assert calendar_sync._location({"places": [{"name": "Pujol", "neighborhood": "Polanco"}]}) == "Pujol, Polanco, Ciudad de México"
        assert calendar_sync._location({"places": [{"name": "Pujol", "neighborhood": "Polanco"}]}, "Paris") == "Pujol, Polanco, Paris"

    def test_a_time_written_to_notion_names_the_trips_zone(self, world):
        assert edits._date_value(date(2026, 10, 28), 19 * 60 + 30, PARIS)["date"]["time_zone"] == "Europe/Paris"
        assert edits._date_value(date(2026, 10, 28), 19 * 60 + 30)["date"]["time_zone"] == "America/Mexico_City"
        assert "time_zone" not in edits._date_value(date(2026, 10, 28), None, PARIS)["date"]

    def test_the_guides_days_are_the_trips_days(self, world):
        rows = [{"props": {"Date": {"start": "2026-10-28T23:30:00.000Z"}, "Headline": "x"}}]
        assert list(guide.trip_days(rows, PARIS)) == ["2026-10-29"] and list(guide.trip_days(rows)) == ["2026-10-28"]

    def test_the_maps_visits_are_the_trips_days(self, world):
        rows = [{"id": "s", "props": {"Stop": "x", "Date": {"start": "2026-10-28T23:30:00.000Z"}, "Place": ["p"]}}]
        assert nearby.plan_visits(rows, PARIS)["p"][0]["date"] == "2026-10-29"
        assert nearby.plan_visits(rows)["p"][0]["date"] == "2026-10-28"

    def test_the_alert_job_runs_on_the_trips_clock_and_plan(self, world, monkeypatch):
        seen = {}
        monkeypatch.setattr(when, "now", lambda trip_id=None: seen.setdefault("clock", trip_id) and datetime(2026, 10, 28, 12, 0))
        monkeypatch.setattr(plan, "build", lambda today, **kw: seen.setdefault("plan", kw.get("trip_id")) and {"synced": False})
        assert alerts.run_alerts_job(trip_id=PARIS) == "no plan to alert on"
        assert seen == {"clock": PARIS, "plan": PARIS}

    def test_the_digest_job_runs_on_the_trips_clock_plan_and_weather(self, world, monkeypatch):
        from apps.trip import digest

        seen = {}
        monkeypatch.setattr(digest, "_refresh", lambda trip_id=None: seen.setdefault("refresh", trip_id) and None)
        monkeypatch.setattr(plan, "build", lambda today, **kw: seen.setdefault("plan", kw.get("trip_id")) and {"synced": False})
        monkeypatch.setattr(outside, "forecast", lambda **kw: seen.setdefault("forecast", kw.get("trip_id")))
        monkeypatch.setattr(outside, "weather_for", lambda iso, trip_id=None: seen.setdefault("weather", trip_id))
        monkeypatch.setattr(digest, "compose", lambda p, t: None)
        digest.run_digest_job(TODAY, PARIS)
        assert seen == {"refresh": PARIS, "plan": PARIS, "forecast": PARIS, "weather": PARIS}


# ── The migration ────────────────────────────────────────────────────────────

class TestTheMigration:
    def test_010_adds_the_columns_and_leaves_mexico_citys_row_empty(self, tmp_path):
        before = tmp_path / "before"
        before.mkdir()
        for name in sorted(os.listdir(trip_db.MIGRATIONS_DIR)):
            if name < "010":
                shutil.copy(os.path.join(trip_db.MIGRATIONS_DIR, name), before / name)
        conn = sqlite3.connect(str(tmp_path / "old.db"))
        conn.row_factory = sqlite3.Row
        migrate.run(conn, str(before))
        assert "city" not in [r[1] for r in conn.execute("PRAGMA table_info(trips)")]
        old = [tuple(r) for r in conn.execute("SELECT * FROM trips")]
        applied = migrate.run(conn, trip_db.MIGRATIONS_DIR)
        assert applied[0] == "010_trip_config.sql"
        cols = [r[1] for r in conn.execute("PRAGMA table_info(trips)")]
        for new in ("city", "local_city", "language", "fx_quote", "fx_rate", "meals"):
            assert new in cols
        row = dict(conn.execute("SELECT * FROM trips WHERE id = ?", (MEXICO,)).fetchone())
        assert [tuple(row[c] for c in cols[:len(old[0])])] == old
        assert all(row[c] is None for c in ("timezone", "currency", "home_lat", "home_lon", "city", "local_city", "language",
                                            "fx_quote", "fx_rate", "meals"))
        conn.close()
