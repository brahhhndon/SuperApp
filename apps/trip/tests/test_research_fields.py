"""The columns the research pass of 2026-10-22 added, as the app reads them.

The Notion app guide ("📱 App guide: data model & features") is the spec: all
of these are written by Claude in Notion and only read here. Values are copied
from the live databases as they stood that day.
"""

from apps.trip import plan


def test_closed_on_trip_days_gives_the_dates_it_names():
    assert plan.closed_days("Closed Mon Oct 26, Mon Nov 2 (regular hours) · Holiday hours: see field") == [
        "10-26", "11-02"]
    assert plan.closed_days("Closed Tue Oct 27 (regular hours) — Google Maps hours; sources conflict") == ["10-27"]
    assert plan.closed_days("Open every trip day (regular hours)") == []
    assert plan.closed_days("Hours unknown") == []
    assert plan.closed_days(None) == []


def test_the_hours_check_mark_is_read_and_taken_off_the_sentence():
    assert plan.hours_mark("✅ Open — Thu 09:00–17:00") == {"state": "open", "text": "Open — Thu 09:00–17:00"}
    assert plan.hours_mark("⚠️ Closes 16:30 but planned ~18:00")["state"] == "warning"
    assert plan.hours_mark("⛔ Not open Mon morning")["state"] == "closed"
    assert plan.hours_mark("❔ No hours in Places")["state"] == "unknown"
    assert plan.hours_mark("— Not a venue (flight)") == {"state": "none", "text": "Not a venue (flight)"}
    assert plan.hours_mark("") is None


def test_escaped_dollars_are_shown_plain_wherever_they_are():
    assert plan.unescape({"Price per person": "MX\\$310-500", "Good for": ["\\$ cheap"], "Score": 3}) == {
        "Price per person": "MX$310-500", "Good for": ["$ cheap"], "Score": 3}


def test_a_place_carries_the_new_columns():
    view = plan.place_view("p", {
        "Name": "Rosetta", "Closed on trip days": "Closed Sun Oct 25, Sun Nov 1 (regular hours)",
        "Open late": True, "Good for": ["Lunch", "Dinner"], "Michelin 2026": ["★"],
        "50 Best 2026": "Latin America's 50 Best 2025 #59 (2025 = latest)",
        "Price per person": "Over MX\\$500 (OpenTable price band, Oct 2026)", "Dress code": "Smart casual",
        "Typical wait": "~30 min on weekends"}, None)
    assert view["closed_days"] == ["10-25", "11-01"]
    assert (view["open_late"], view["good_for"], view["michelin"]) == (True, ["Lunch", "Dinner"], ["★"])
    assert view["price_pp"] == "Over MX$500 (OpenTable price band, Oct 2026)"
    assert (view["reservation_window"], view["dress_code"]) == ("", "Smart casual")


def stop(name, order, starts, date="2026-10-23"):
    return {"name": name, "order": order, "starts": starts, "date": date}


def test_a_day_runs_in_notions_order_not_a_guessed_clock():
    """"Late lunch after landing" (order 0.5) is not ten at night."""
    stops = [stop("Lardo", 2, 1230), stop("Flight", 0, 370), stop("Caramelos", 0.5, 1320),
             stop("Walk", 1, 1080), stop("Unordered", None, 600), stop("Next day", 1, 500, "2026-10-24")]
    assert [s["name"] for s in plan.in_order(stops)] == [
        "Flight", "Caramelos", "Walk", "Lardo", "Unordered", "Next day"]
