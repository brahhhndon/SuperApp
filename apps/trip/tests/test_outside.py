"""The weather and the peso, read from outside and kept.

The services are played by httpx transports answering in the shapes read
from them on 2026-10-18: Open-Meteo's parallel arrays with `2026-10-18T00:00`
stamps in Mexico City time, Frankfurter's `{date, base, quote, rate}`.
"""

import json
from datetime import date

import httpx
import pytest

from apps.trip import db as trip_db, digest, outside, plan


@pytest.fixture(autouse=True)
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()


def open_meteo(day="2026-10-28", rain=None):
    hours = list(range(24))
    rain = rain if rain is not None else {15: 70, 16: 80, 17: 40}
    return {
        "timezone": "America/Mexico_City",
        "hourly": {"time": ["{}T{:02d}:00".format(day, h) for h in hours],
                   "temperature_2m": [54 + h * 1.1 for h in hours],
                   "precipitation_probability": [rain.get(h, 5) for h in hours],
                   "precipitation": [0.0] * 24},
        "daily": {"time": [day], "temperature_2m_max": [75.9], "temperature_2m_min": [52.9],
                  "precipitation_probability_max": [80]},
    }


def transport(weather=None, fx=None, calls=None):
    calls = calls if calls is not None else []

    def handle(request):
        calls.append(request.url.host)
        if "open-meteo" in request.url.host:
            assert request.url.params["timezone"] == "America/Mexico_City"
            assert request.url.params["forecast_days"] == "16"
            assert request.url.params["temperature_unit"] == "fahrenheit"
            return httpx.Response(200, json=weather or open_meteo())
        if "frankfurter" in request.url.host:
            return httpx.Response(200, json=fx or {"date": "2026-10-18", "base": "MXN", "quote": "USD", "rate": 0.05427})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handle)), calls


class TestWeather:
    def test_one_entry_per_day_with_the_hours_that_matter_and_a_summary(self):
        client, _ = transport()
        got = outside.forecast(client=client)
        day = got["days"]["2026-10-28"]
        assert (day["high"], day["low"], day["rain_max"]) == (75.9, 52.9, 80)
        assert [h["h"] for h in day["hours"]][:3] == [7, 8, 9] and day["hours"][-1]["h"] == 23
        assert day["summary"] == "76°F / 53°F · rain likely from 3:00pm"
        assert got["source"] == "Open-Meteo" and got["fetched_at"]

    @pytest.mark.parametrize("rain,words", [({12: 35}, "a chance of rain"), ({}, "dry")])
    def test_the_rain_phrase(self, rain, words):
        client, _ = transport(weather=open_meteo(rain=rain))
        assert outside.forecast(client=client)["days"]["2026-10-28"]["summary"].endswith(words)

    def test_kept_three_hours_and_a_failure_keeps_the_last_copy(self, monkeypatch):
        client, calls = transport()
        outside.forecast(client=client)
        outside.forecast(client=client)
        assert calls.count("api.open-meteo.com") == 1
        down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
        again = outside.forecast(force=True, client=down)
        assert again["days"]["2026-10-28"]["summary"] and again["stale"] is True
        assert outside.weather_for("2026-10-28")["high"] == 75.9


class TestPesos:
    def test_the_rate_and_its_date(self):
        client, _ = transport()
        assert outside.rate(client=client) == {"source": "Frankfurter", "base": "MXN", "quote": "USD",
                                               "rate": 0.05427, "date": "2026-10-18",
                                               "fetched_at": outside.rate(client=client)["fetched_at"]}

    def test_a_wild_rate_is_refused(self):
        client, _ = transport(fx={"date": "2026-10-18", "base": "MXN", "quote": "USD", "rate": 18.4})
        got = outside.rate(client=client)
        assert "not credible" in got["error"] and "rate" not in got


class TestTheMorningBrief:
    def built(self, today="2026-10-28"):
        return {
            "synced": True, "to_book": [], "reminders": [],
            "trip": {"name": "Mexico City", "start": "2026-10-23", "end": "2026-11-02"},
            "days": [{"date": today, "title": "Coyoacán + Em’s counter",
                      "warnings": ["Em reconfirmation is due by Mon Oct 26."],
                      "stops": [
                          {"name": "Breakfast: Comal Oculto", "time": "9:30", "starts": 570, "optional": False,
                           "booking": {"status": "none-needed"}},
                          {"name": "Casa Azul (outside)", "time": "11:00", "starts": 660, "optional": True,
                           "booking": {"status": "none-needed"}},
                          {"name": "Em: kitchen counter", "time": "21:30", "starts": 1290, "optional": False,
                           "booking": {"status": "booked"},
                           "reservation": {"number": "TOCK-R-EXAMPLE1", "platform": "Tock"}},
                      ]}],
            "weather_today": {"summary": "76°F / 53°F · rain likely from 15:00"},
        }

    def test_a_trip_day_speaks_even_with_nothing_due(self):
        title, body = digest.compose(self.built(), date(2026, 10, 28))
        assert title == "Day 6: Coyoacán + Em’s counter"
        assert body.split("\n") == [
            "⚠ Em reconfirmation is due by Mon Oct 26.",
            "First: 9:30am Breakfast: Comal Oculto",
            "Tonight: 9:30pm Em: kitchen counter (#TOCK-R-EXAMPLE1 · Tock)",
            "Weather: 76°F / 53°F · rain likely from 3:00pm",
        ]

    def test_before_the_trip_the_old_rule_holds(self):
        assert digest.compose(self.built(), date(2026, 10, 18)) is None

    def test_the_job_reads_the_weather_for_the_brief(self, monkeypatch):
        monkeypatch.setattr(digest, "_refresh", lambda trip_id=None: None)
        monkeypatch.setattr(plan, "build", lambda today, **kw: self.built())
        seen = {}
        monkeypatch.setattr(outside, "forecast", lambda **kw: seen.setdefault("fetched", True))
        monkeypatch.setattr(outside, "weather_for", lambda iso, trip_id=None: {"summary": "dry"})
        monkeypatch.setattr(digest, "compose", lambda p, t: seen.setdefault("weather", p.get("weather_today")) and None)
        monkeypatch.setattr(digest.push, "subscriptions", lambda: [], raising=False) if hasattr(digest, "push") else None
        digest.run_digest_for(date(2026, 10, 28))
        assert seen == {"fetched": True, "weather": {"summary": "dry"}}
