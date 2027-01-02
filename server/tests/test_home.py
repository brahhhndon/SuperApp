"""Home's wording (server/home.py), without a database.

Each tile has to say something true and current, point where it says, and
stay on screen when it has nothing to say. The endpoint that gathers the
facts is covered in test_merged.py.
"""

from __future__ import annotations

import os
import sys
from datetime import date

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for path in (REPO, os.path.join(REPO, "server")):
    if path not in sys.path:
        sys.path.insert(0, path)

from server import home  # noqa: E402

MON = date(2026, 10, 26)


def trip(start="2026-10-28", end="2026-11-02", days=None, to_book=0, booked=0):
    return {
        "synced": True,
        "trip": {"name": "Mexico City", "start": start, "end": end},
        "counts": {"to_book": to_book, "booked": booked},
        "days": days or [],
    }


def stop(name, starts=None, time="", place=None):
    return {"name": name, "starts": starts, "time": time,
            "places": [{"name": place}] if place else []}


def build(**over):
    facts = dict(today=MON, minute=9 * 60, built={}, attention=None, nights=[], meals=[],
                 saved=[], career=None)
    facts.update(over)
    return home.build(**facts)


class TestEveryTileIsAlwaysThere:
    def test_an_empty_world_still_has_every_tile_all_quiet(self):
        out = build()
        assert list(out["tiles"]) == ["today", "trip", "dining", "kitchen", "city", "career", "money"]
        assert all(t["quiet"] for t in out["tiles"].values())
        assert out["hero"]["kind"] == "none"

    def test_money_says_how_to_start_until_a_bank_is_connected(self):
        assert build()["tiles"]["money"] == {"line": "Connect a bank", "href": "/money",
                                             "more": "Safe to spend, bills and cards", "quiet": True}

    def test_money_leads_with_safe_to_spend_and_the_next_bill(self):
        money = {"connected": True, "safe": 1840.4, "short": 0,
                 "leaving": [{"name": "Amex statement", "date": "2026-11-05", "amount": 1084.16}],
                 "low": {"date": "2026-11-09", "balance": 2635.84}}
        tile = build(money=money)["tiles"]["money"]
        assert (tile["line"], tile["more"], tile["href"], tile["quiet"]) == (
            "$1,840 safe to spend", "Amex statement Thu", "/money", False)

    def test_money_running_short_says_when(self):
        money = {"connected": True, "safe": -310, "short": 310, "leaving": [],
                 "low": {"date": "2026-11-09", "balance": 190}}
        tile = build(money=money)["tiles"]["money"]
        assert tile["line"] == "Short before payday" and tile["more"].startswith("$310 short on ")

    def test_the_trip_tile_is_there_between_trips(self):
        """2026-10-26: the trip tile is always present."""
        assert build()["tiles"]["trip"]["line"] == "No trip synced"
        past = build(built=trip(start="2026-09-01", end="2026-09-05"))["tiles"]["trip"]
        assert past == {"line": "Mexico City", "more": "Ended Sep 5", "href": "/trip", "quiet": True}

    def test_a_section_that_failed_says_so_instead_of_looking_empty(self):
        out = build(errors={"kitchen": "OperationalError: no such table"})
        assert out["tiles"]["kitchen"]["line"] == "Couldn't load"
        assert out["tiles"]["kitchen"]["error"] is True
        assert out["tiles"]["kitchen"]["href"] == "/kitchen#week"
        assert "kitchen" in out["errors"]


class TestTrip:
    def test_countdown_before_it_starts(self):
        t = build(built=trip(to_book=2))["tiles"]["trip"]
        assert (t["line"], t["more"]) == ("Mexico City in 2 days", "2 stops to book")
        assert build(built=trip(start="2026-10-27"))["tiles"]["trip"]["line"] == "Mexico City tomorrow"

    def test_day_n_of_m_and_what_is_left(self):
        days = [{"date": "2026-10-29", "title": "Coyoacán",
                 "stops": [stop("Breakfast", 8 * 60), stop("Frida Kahlo Museum", 11 * 60, place="Casa Azul"),
                           stop("Dinner", None, "Dinner")]}]
        out = build(today=date(2026, 10, 29), minute=10 * 60, built=trip(days=days))
        assert out["tiles"]["trip"]["line"] == "Day 2 of 6"
        assert out["tiles"]["trip"]["more"] == "2 stops left today"
        assert out["trip"] == {"name": "Mexico City", "n": 2, "of": 6}
        # The hero follows the trip like a Live Activity: the next stop, in 12-hour time.
        hero = out["hero"]
        assert (hero["label"], hero["soon"], hero["title"], hero["time"], hero["detail"]) == (
            "Next", "in 1 hr", "Frida Kahlo Museum", "11:00am", "Casa Azul")
        assert hero["then"] == "Dinner"

    def test_the_answer_says_when_it_was_true_and_when_the_stop_starts(self):
        """So a saved copy, shown with no signal, can count down by itself
        and say how old it is (2026-10-27)."""
        from datetime import datetime, timedelta, timezone

        cdmx = timezone(timedelta(hours=-6))
        days = [{"date": "2026-10-29", "title": "", "stops": [stop("Frida Kahlo Museum", 11 * 60)]}]
        out = build(today=date(2026, 10, 29), minute=10 * 60, built=trip(days=days),
                    at=datetime(2026, 10, 29, 10, 0, 7, 500, tzinfo=cdmx))
        assert out["at"] == "2026-10-29T10:00:07-06:00"
        assert out["hero"]["starts_at"] == "2026-10-29T11:00:00-06:00"
        # Nothing with a clock in the hero: nothing to count down to.
        assert "starts_at" not in build(at=datetime(2026, 10, 26, 9, 0, tzinfo=cdmx))["hero"]

    def test_how_long_until_the_next_stop(self):
        assert [home.until(s, 600) for s in (600, 640, 725, 780, 900, None, 500)] == [
            "now", "in 40 min", "in 2 hr 5 min", "", "", "", ""]

    def test_after_the_last_clock_the_untimed_stop_is_next(self):
        stops = [stop("Breakfast", 8 * 60), stop("Dinner", None, "Late")]
        assert home.next_stop(stops, 20 * 60)["name"] == "Dinner"
        assert home.next_stop([stop("Breakfast", 8 * 60)], 20 * 60) is None

    def test_a_canceled_or_sold_out_stop_is_never_next(self):
        """Alerts, the digest and the calendar already skip them; Home showed
        a canceled table as the next thing to go to (2026-10-27)."""
        gone = dict(stop("Handshake", 13 * 60), booking={"status": "cancelled"})
        full = dict(stop("Pujol", 14 * 60), booking={"status": "sold-out"})
        days = [{"date": "2026-10-29", "title": "", "stops": [gone, full, stop("Mercado", 16 * 60)]}]
        out = build(today=date(2026, 10, 29), minute=12 * 60, built=trip(days=days))
        assert out["hero"]["title"] == "Mercado"
        assert "then" not in out["hero"]
        assert out["tiles"]["trip"]["more"] == "1 stop left today"

    def test_next_goes_by_the_clock_not_notion_s_order(self):
        days = [{"date": "2026-10-29", "title": "", "stops": [
            stop("Dinner at Rosetta", 20 * 60), stop("Lunch at Contramar", 14 * 60)]}]
        hero = build(today=date(2026, 10, 29), minute=12 * 60, built=trip(days=days))["hero"]
        assert (hero["title"], hero["then"]) == ("Lunch at Contramar", "Dinner at Rosetta · 8:00pm")

    def test_a_stop_under_way_is_now_until_it_ends(self):
        """The Trip screen's card said Now while Home had already moved on."""
        stops = [dict(stop("Lucha libre", 19 * 60), ends=21 * 60), stop("Mezcal bar", 22 * 60)]
        days = [{"date": "2026-10-29", "title": "", "stops": stops}]
        hero = build(today=date(2026, 10, 29), minute=20 * 60, built=trip(days=days))["hero"]
        assert (hero["label"], hero["title"], hero["then"]) == ("Now", "Lucha libre", "Mezcal bar · 10:00pm")
        # No end given: an hour.
        assert home.now_and_next([stop("Tacos", 13 * 60)], 13 * 60 + 59)[0]["name"] == "Tacos"
        assert home.now_and_next([stop("Tacos", 13 * 60)], 14 * 60)[0] is None

    def test_last_night_s_stop_is_still_now_after_midnight(self):
        """A bar from 11:00pm to 2:00am left the card at midnight (review, Dec 24 2026)."""
        days = [{"date": "2026-10-29", "title": "", "stops": [dict(stop("Mezcal bar", 23 * 60), ends=26 * 60)]},
                {"date": "2026-10-30", "title": "", "stops": [stop("Coffee"), stop("Breakfast", 9 * 60)]}]

        def at(minute):
            return build(today=date(2026, 10, 30), minute=minute, built=trip(days=days))["hero"]

        assert (at(60)["label"], at(60)["title"], at(60)["then"]) == ("Now", "Mezcal bar", "Breakfast · 9:00am")
        assert at(60)["time"] == "11:00pm"
        assert (at(120)["label"], at(120)["title"]) == ("Next", "Breakfast")

    def test_a_planned_stop_is_next_before_an_optional_one(self):
        stops = [dict(stop("Maybe a bookshop", 15 * 60), optional=True), stop("Dinner", 19 * 60)]
        assert home.next_stop(stops, 14 * 60)["name"] == "Dinner"
        assert home.next_stop(stops[:1], 14 * 60)["name"] == "Maybe a bookshop"

    def test_after_the_day_s_last_stop_tomorrow_s_first_leads(self):
        days = [{"date": "2026-10-29", "title": "", "stops": [stop("Breakfast", 8 * 60)]},
                {"date": "2026-10-30", "title": "Teotihuacán", "stops": [
                    stop("Pyramids", 9 * 60, place="Teotihuacán"), stop("Balloon", 6 * 60 + 30)]}]
        hero = build(today=date(2026, 10, 29), minute=21 * 60, built=trip(days=days))["hero"]
        assert (hero["label"], hero["title"], hero["time"]) == ("Tomorrow", "Balloon", "6:30am")
        assert "starts_at" not in hero and "soon" not in hero

    def test_a_finished_day_says_so(self):
        days = [{"date": "2026-10-29", "title": "Coyoacán", "stops": [stop("Breakfast", 8 * 60)]}]
        out = build(today=date(2026, 10, 29), minute=22 * 60, built=trip(days=days))
        assert out["hero"]["title"] == "That's the day"
        assert out["tiles"]["trip"]["more"] == "Done for today"


class TestTheOtherSections:
    def test_tonight_tomorrow_and_weekday(self):
        assert home.when_label(MON, MON, evening=True) == "Tonight"
        assert home.when_label(date(2026, 10, 27), MON) == "Tomorrow"
        assert home.when_label(date(2026, 10, 29), MON) == "Thu"
        assert home.when_label(date(2026, 11, 12), MON) == "Nov 12"

    def test_every_stored_time_reads_the_app_s_way(self):
        assert [home.clock(t) for t in ("19:30", "7:30 PM", "8:00 pm", "9 a.m.", "", None, "Late")] == [
            "7:30pm", "7:30pm", "8:00pm", "9:00am", "", "", "Late"]

    def test_dining_shows_the_next_night_in_12_hour_time(self):
        nights = [{"date": "2026-10-29", "name": "Lilia", "status": "confirmed", "time": "19:30"},
                  {"date": "2026-10-31", "name": "Via Carota", "status": "planned", "time": None}]
        t = build(nights=nights)["tiles"]["dining"]
        assert t["line"] == "Thu · Lilia"
        assert t["more"] == "7:30pm · confirmed"
        assert t["quiet"] is False

    def test_a_table_release_today_is_date_night_s_news(self):
        """A starred restaurant releasing tables today (Needs-you's dining
        drops) leads the tile when nothing is planned."""
        drop = {"id": "drop:7:2026-10-26T10:00", "level": "today", "section": "dining",
                "title": "Torrisi releases tables at 10am"}
        t = build(attention={"counts": {"today": 1}, "items": [drop]})["tiles"]["dining"]
        assert (t["line"], t["more"], t["quiet"]) == ("Torrisi releases tables at 10am", "Book from Date Night", False)
        nights = [{"date": "2026-10-29", "name": "Lilia", "status": "planned", "time": None}]
        t = build(attention={"items": [drop, dict(drop, id="drop:8:x")]}, nights=nights)["tiles"]["dining"]
        assert (t["line"], t["more"]) == ("Thu · Lilia", "2 releases today")

    def test_a_canceled_night_is_not_the_next_one(self):
        nights = [{"date": "2026-10-26", "name": "Gone", "status": "cancelled", "time": None}]
        assert build(nights=nights)["tiles"]["dining"]["quiet"] is True

    def test_kitchen_counts_the_week(self):
        meals = [{"date": "2026-10-27", "title": "Short ribs"}, {"date": "2026-10-28", "title": "Pasta"}]
        t = build(meals=meals)["tiles"]["kitchen"]
        assert (t["line"], t["more"], t["href"]) == ("Tomorrow · Short ribs", "2 this week", "/kitchen#week")

    def test_a_tile_never_repeats_the_hero(self):
        """The demo copy showed tonight's salmon twice, in the hero and in
        Recipes (2026-10-26). The tile moves on to the next meal."""
        meals = [{"date": "2026-10-26", "title": "Short ribs"}, {"date": "2026-10-28", "title": "Pasta"}]
        out = build(meals=meals)
        assert out["hero"]["title"] == "Short ribs"
        assert (out["tiles"]["kitchen"]["line"], out["tiles"]["kitchen"]["more"]) == ("Wed · Pasta", "2 this week")
        alone = build(meals=meals[:1])["tiles"]["kitchen"]
        assert (alone["line"], alone["quiet"]) == ("Nothing else planned", True)
        # Not the hero's section: the tile leads with tonight as usual.
        nights = [{"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30", "notes": ""}]
        assert build(nights=nights, meals=meals)["tiles"]["kitchen"]["line"] == "Tonight · Short ribs"

    def test_city_names_the_first_saved_event(self):
        saved = [{"date": "2026-10-31", "title": "Village Halloween Parade", "venue": "Sixth Ave", "time": "19:00"}]
        t = build(saved=saved)["tiles"]["city"]
        assert t["line"] == "Sat · Village Halloween Parade"
        assert t["more"] == "7:00pm · Sixth Ave"

    def test_career_leads_with_the_review_queue(self):
        assert build(career={"to_review": 3, "achievements": 40, "talks": 2})["tiles"]["career"]["line"] == "3 claims to review"
        calm = build(career={"to_review": 0, "achievements": 1, "talks": 0})["tiles"]["career"]
        assert calm["line"] == "1 achievement · 0 talks" and calm["quiet"] is True

    def test_sunday_s_review_is_on_the_today_tile_after_anything_urgent(self):
        tile = build(review_due=True)["tiles"]["today"]
        assert (tile["line"], tile["href"], tile["quiet"]) == ("Weekly check-in ready", "/review", False)
        urgent = build(review_due=True, attention={"counts": {"now": 1}})["tiles"]["today"]
        assert urgent["line"] == "1 thing needs you now"

    def test_today_reads_the_needs_you_counts(self):
        assert build(attention={"counts": {"now": 1, "today": 2}})["tiles"]["today"]["line"] == "1 thing needs you now"
        assert build(attention={"counts": {"now": 2, "today": 0}})["tiles"]["today"]["line"] == "2 things need you now"
        assert build(attention={"counts": {"now": 0, "today": 3}})["tiles"]["today"]["line"] == "3 things for today"


class TestTheHero:
    def test_needs_you_now_beats_tonight(self):
        attention = {"counts": {"now": 1}, "items": [
            {"level": "now", "title": "Table at Torrisi drops at 10am", "detail": "", "section": "dining"}]}
        nights = [{"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30"}]
        assert build(attention=attention, nights=nights)["hero"]["kind"] == "needs"

    def test_what_needs_you_now_opens_its_own_page_not_the_one_you_are_on(self):
        """The hero's button went to /today, the page it is on: nothing
        happened, in the 15 minutes before a release (Dec 23)."""
        drop = {"level": "now", "title": "Torrisi releases tables at 10:00am", "section": "dining",
                "actions": [{"label": "Book", "href": "/dining#board?drop=7"}]}
        assert build(attention={"counts": {"now": 1}, "items": [drop]})["hero"]["href"] == "/dining#board?drop=7"
        # One with only an in-place action (Undo) opens the bell, where that action is.
        undo = {**drop, "actions": [{"label": "Undo", "op": "undo"}]}
        assert build(attention={"counts": {"now": 1}, "items": [undo]})["hero"]["href"] == "/today?needs=1"

    def test_tonight_in_order_table_then_meal_then_event(self):
        nights = [{"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30", "notes": ""}]
        meals = [{"date": "2026-10-26", "title": "Short ribs"}]
        saved = [{"date": "2026-10-26", "title": "Jazz", "venue": "Smalls", "time": "21:00"}]
        assert build(nights=nights, meals=meals, saved=saved)["hero"]["title"] == "Lilia"
        assert build(meals=meals, saved=saved)["hero"]["title"] == "Short ribs"
        assert build(saved=saved)["hero"]["time"] == "9:00pm"

    NOON = {"date": "2026-10-26", "title": "Noon show", "venue": "Elsewhere", "time": "12:00pm"}
    LILIA = {"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30", "notes": ""}
    RIBS = {"date": "2026-10-26", "title": "Short ribs"}

    def at(self, hour, minute=0, **plans):
        out = build(minute=hour * 60 + minute, **plans)["hero"]
        return out["label"], out["title"], out.get("then")

    def test_whatever_comes_next_leads_by_the_clock(self):
        """A noon show was hidden behind dinner all day (the owner, 2027-01-01:
        "Show what comes next")."""
        plans = dict(nights=[self.LILIA], saved=[self.NOON])
        assert self.at(9, **plans) == ("Today", "Noon show", "Lilia · 7:30pm")
        assert self.at(12, 30, **plans) == ("Now", "Noon show", "Lilia · 7:30pm")
        assert self.at(15, **plans) == ("Tonight", "Lilia", None)
        assert self.at(20, **plans) == ("Now", "Lilia", None)
        assert self.at(23, **plans) == ("Tonight", "Lilia", None)      # over, and still the evening's

    def test_the_next_plan_takes_over_from_one_still_under_way(self):
        early = {**self.NOON, "title": "Early set", "time": "6:00pm"}
        assert self.at(19, nights=[self.LILIA], saved=[early]) == ("Now", "Early set", "Lilia · 7:30pm")
        assert self.at(19, 30, nights=[self.LILIA], saved=[early]) == ("Now", "Lilia", None)

    def test_a_dinner_with_no_time_stands_at_dinnertime_and_is_never_now(self):
        late = {**self.NOON, "title": "Late set", "time": "10:00pm"}
        for dinner in (dict(meals=[self.RIBS]), dict(nights=[{**self.LILIA, "name": "Short ribs", "time": None}])):
            assert self.at(9, saved=[self.NOON, late], **dinner) == ("Today", "Noon show", "Short ribs")
            assert self.at(19, 30, saved=[self.NOON, late], **dinner) == ("Tonight", "Short ribs", "Late set · 10:00pm")
            assert self.at(21, saved=[self.NOON, late], **dinner) == ("Today", "Late set", None)

    def test_a_table_at_lunch_leaves_the_evening_to_the_meal(self):
        lunch = {**self.LILIA, "time": "13:00"}
        assert self.at(9, nights=[lunch], meals=[self.RIBS]) == ("Today", "Lilia", "Short ribs")
        assert self.at(16, nights=[lunch], meals=[self.RIBS]) == ("Tonight", "Short ribs", None)
        assert self.at(9, nights=[self.LILIA], meals=[self.RIBS]) == ("Tonight", "Lilia", None)

    def test_an_event_with_no_time_waits_for_the_timed_ones(self):
        loose = {**self.NOON, "title": "Open studios", "time": ""}
        assert self.at(9, nights=[self.LILIA], saved=[loose])[1] == "Lilia"
        assert self.at(22, nights=[self.LILIA], saved=[loose])[1] == "Open studios"

    def test_something_urgent_keeps_its_place(self):
        attention = {"counts": {"now": 1}, "items": [{"level": "now", "title": "Card payment due", "section": "money"}]}
        assert self.at(11, 50, attention=attention, saved=[self.NOON])[1] == "Card payment due"

    def test_it_says_when_the_card_changes(self):
        from datetime import datetime, timedelta, timezone

        def changes(hour, **plans):
            at = datetime(2026, 10, 26, hour, tzinfo=timezone(timedelta(hours=-4)))
            return build(minute=hour * 60, at=at, **plans)["hero"].get("changes_at")
        plans = dict(nights=[self.LILIA], saved=[self.NOON])
        assert changes(9, **plans) == "2026-10-26T12:00:00-04:00"      # it starts
        assert changes(12, **plans) == "2026-10-26T15:00:00-04:00"     # it is over
        assert changes(14, nights=[self.LILIA], saved=[{**self.NOON, "time": "5:00pm"}]) == "2026-10-26T17:00:00-04:00"
        assert changes(18, nights=[self.LILIA], saved=[{**self.NOON, "time": "5:00pm"}]) == "2026-10-26T19:30:00-04:00"
        assert changes(23, **plans) is None

    def test_her_surprise_night_gives_away_no_time(self):
        """Her view has none, so it stands where any dinner would."""
        hers = {"date": "2026-10-26", "name": "Busy", "status": "planned", "time": None, "locked": True}
        out = build(nights=[hers], saved=[self.NOON], minute=9 * 60)["hero"]
        assert (out["title"], out["then"]) == ("Noon show", "Busy")
        assert build(nights=[hers], minute=19 * 60 + 30)["hero"]["label"] == "Tonight"

    def test_tonights_meal_opens_its_recipe(self):
        """It opened the week, and the recipe was one more tap away (Oct 29)."""
        meals = [{"date": "2026-10-26", "title": "Short ribs", "recipeId": "r-42"}]
        assert build(meals=meals)["hero"]["href"] == "/kitchen?open=r-42"
        assert build(meals=[{"date": "2026-10-26", "title": "Leftovers"}])["hero"]["href"] == "/kitchen#week"

    def test_a_trip_two_weeks_out_is_the_hero_but_not_a_month_out(self):
        assert build(built=trip())["hero"]["kind"] == "trip"
        assert build(built=trip(start="2026-12-01", end="2026-12-05"))["hero"]["kind"] == "none"

    def test_no_24_hour_time_anywhere(self):
        """The sweep that found "9:00" on the trip (2026-10-25), for Home's own words."""
        import re

        nights = [{"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30", "notes": ""}]
        saved = [{"date": "2026-10-27", "title": "Jazz", "venue": "Smalls", "time": "21:00"}]
        text = repr(build(nights=nights, saved=saved))
        assert not re.search(r"\b(1[3-9]|2[0-3]|0\d):[0-5]\d\b", text)


class TestNotesStayInTheApp:
    """A night's notes hold confirmation numbers; the hero is also the Home
    Screen widget's (server/widgets.py), so they are on neither."""

    NIGHT = {"date": "2026-10-26", "name": "Lilia", "status": "confirmed", "time": "19:30",
             "notes": "Conf #A1B2C3, ask for the corner table"}

    def test_the_hero_leaves_notes_out(self):
        hero = build(nights=[self.NIGHT])["hero"]
        assert (hero["title"], hero["time"], hero["detail"]) == ("Lilia", "7:30pm", "")

    def test_the_widget_leaves_notes_out(self):
        from server import widgets

        out = widgets.from_home(build(nights=[self.NIGHT]))
        assert "A1B2C3" not in repr(out)


class TestTheWidgetNamesNoSurpriseRelease:
    """A release for a surprise night is named on the widget's hero and Date
    Night tile (review of 2026-11-15, server-deploy #7); the widget says only
    that a table releases, and when."""

    ITEMS = {"items": [
        {"id": "drop:41:2026-11-21T10:00:00", "level": "now", "section": "dining",
         "title": "Carbone releases tables at 10:00am", "detail": "Books open: Carbone — for Sat, Nov 21",
         "actions": [{"label": "Book", "href": "/dining#board?drop=41"}],
         "at": "2026-11-21T10:00:00"},
        {"id": "drop:7:2026-11-21T11:00:00", "level": "today", "section": "dining",
         "title": "Lilia releases tables at 11:00am", "detail": "Books open: Lilia — 3 nights",
         "at": "2026-11-21T11:00:00"},
    ], "counts": {"now": 1, "today": 1}}

    def test_a_surprise_release_is_unnamed_and_an_ordinary_one_is_not(self):
        from server import widgets

        out = widgets.quiet_releases(self.ITEMS, hidden={"drop:41:2026-11-21T10:00:00"})
        assert out["items"][0]["actions"] == [{"label": "Book", "href": "/dining#board"}]     # nor its link, by id
        assert "Carbone" not in str(out) and "Lilia" in str(out)
        assert out["items"][0]["title"] == "A table releases at 10:00am" and out["items"][0]["detail"] == ""
        assert out["counts"] == self.ITEMS["counts"]

    def test_when_the_surprises_cannot_be_read_no_release_is_named(self, monkeypatch):
        from server import widgets

        def boom(now=None):
            raise RuntimeError("db down")

        monkeypatch.setattr(widgets, "_surprise_release_ids", boom)
        out = widgets.quiet_releases(self.ITEMS)
        assert "Carbone" not in str(out) and "Lilia" not in str(out)

    def test_the_hero_built_from_it_names_nothing(self):
        from server import widgets

        answer = build(attention=widgets.quiet_releases(self.ITEMS, hidden={"drop:41:2026-11-21T10:00:00"}))
        assert "Carbone" not in str(widgets.from_home(answer))


class TestMoneyTilePacing:
    def test_connected_money_includes_pay_period_pacing(self):
        t = build(money={
            "connected": True,
            "safe": 1500.0,
            "checking_total": 3000.0,
            "cushion": 1000.0,
            "per_day": 150.0,
            "days": [{"date": "2026-10-26", "balance": 3000.0}] * 11,
            "leaving": [],
            "short": 0.0,
        })["tiles"]["money"]
        assert t["line"] == "$1,500 safe to spend"
        assert t["pacing"] == {"ratio": 0.75, "days_left": 10, "per_day": 150.0, "short": False}

    def test_an_old_checking_balance_comes_with_its_day_and_a_current_one_changes_nothing(self):
        old = "2026-10-20T17:00:00Z"
        money = {"connected": True, "safe": 1500.0, "leaving": [], "checking_total": 3000.0}
        checking = [{"name": "Everyday", "amount": 1000.0, "as_of": old}, {"name": "Bills", "amount": 2000.0, "as_of": None}]
        t = build(money={**money, "checking": checking})["tiles"]["money"]
        assert t["old_checking"] == [{"name": "Everyday", "since": old}]
        now = build(money={**money, "checking": [{**a, "as_of": None} for a in checking]})["tiles"]["money"]
        assert now == build(money=money)["tiles"]["money"] and "old_checking" not in now

    def test_disconnected_money_omits_pacing(self):
        t = build(money={"connected": False})["tiles"]["money"]
        assert "pacing" not in t

    def test_money_series_requires_at_least_two_points_for_sparkline(self):
        base = {
            "connected": True,
            "safe": 1500.0,
            "checking_total": 3000.0,
            "cushion": 1000.0,
            "per_day": 150.0,
            "days": [{"date": "2026-10-26", "balance": 3000.0}] * 3,
            "leaving": [],
            "short": 0.0,
        }
        one_pt = build(money={**base, "series": [{"date": "2026-10-26", "balance": 3000.0}]})["tiles"]["money"]
        assert "series" not in one_pt

        many_pts = build(money={
            **base,
            "series": [
                {"date": "2026-10-26", "balance": 3000.0},
                {"date": "2026-10-27", "balance": 2700.0},
                {"date": "2026-10-28", "balance": 2400.0},
            ],
        })["tiles"]["money"]
        assert many_pts["pacing"]["series"] == [
            {"date": "2026-10-26", "balance": 3000.0},
            {"date": "2026-10-27", "balance": 2700.0},
            {"date": "2026-10-28", "balance": 2400.0},
        ]

    def test_kitchen_pantry_coverage_and_active_trip_weather_only(self):
        out = build(
            built=trip(start="2026-10-25", end="2026-10-28", days=[{"date": "2026-10-26", "stops": []}]),
            meals=[{"date": MON.isoformat(), "title": "Salmon"}],
            pantry_coverage=(3, 4),
            trip_weather={"low": 54.4, "high": 72.6},
        )
        assert out["tiles"]["kitchen"]["pantry_matched"] == 3
        assert out["tiles"]["kitchen"]["pantry_total"] == 4
        assert out["tiles"]["trip"]["weather_low"] == 54
        assert out["tiles"]["trip"]["weather_high"] == 73

        upcoming = build(
            built=trip(start="2026-10-28", end="2026-11-02"),
            pantry_coverage=(0, 0),
            trip_weather={"low": 54, "high": 72},
        )
        assert "pantry_total" not in upcoming["tiles"]["kitchen"]
        assert "weather_low" not in upcoming["tiles"]["trip"]


class TestTheEveningsEvents:
    JAZZ = {"date": "2026-10-26", "title": "Matinee", "venue": "Smalls", "time": "2:00pm"}
    LATE = {"date": "2026-10-26", "title": "Late set", "venue": "Smalls", "time": "10:00pm"}
    LOOSE = {"date": "2026-10-26", "title": "Open studios", "venue": "", "time": ""}

    def test_by_the_clock_and_not_by_the_letters(self):
        rows = home.by_clock([self.LOOSE, self.LATE, self.JAZZ, {**self.LATE, "date": "2026-10-25"}])
        assert [(r["date"][-2:], r["title"]) for r in rows] == [
            ("25", "Late set"), ("26", "Matinee"), ("26", "Late set"), ("26", "Open studios")]

    def test_one_that_is_over_is_no_longer_up_next(self):
        saved = [self.JAZZ, self.LATE]
        assert build(saved=saved, minute=16 * 60)["hero"]["title"] == "Matinee"
        assert build(saved=saved, minute=17 * 60)["hero"]["title"] == "Late set"
        assert build(saved=[self.LOOSE], minute=22 * 60)["hero"]["title"] == "Open studios"


def test_tonights_coverage_is_not_drawn_under_tomorrows_meal():
    meals = [{"date": "2026-10-26", "title": "Short ribs"}, {"date": "2026-10-27", "title": "Pozole"}]
    tile = build(meals=meals, pantry_coverage={"have": 3, "total": 9})["tiles"]["kitchen"]
    assert "Pozole" in tile["line"] and "3" not in repr({k: v for k, v in tile.items() if k != "href"})
