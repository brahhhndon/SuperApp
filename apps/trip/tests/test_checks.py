"""Plan checks: Itinerary fields that contradict each other, read-only."""

from apps.trip.checks import plan_checks


def stop(sid, name, starts=None, ends=None, optional=False, booked=False, exact=True, day="2026-10-26",
         booking_state="To book", reservation=None):
    return {"id": sid, "name": name, "date": day, "day": None, "time": "", "starts": starts,
            "ends": ends if ends is not None else (starts + 60 if starts is not None else None),
            "exact": exact, "optional": optional, "booking_state": booking_state,
            "reservation": {"status": reservation},
            "booking": {"status": "booked" if booked else "to-book"}}


def test_no_booking_needed_with_a_sold_out_or_requested_reservation():
    found = plan_checks([
        stop("a", "Contramar", booking_state="No booking needed", reservation="Sold out"),
        stop("b", "Bar Mauro", booking_state="No booking needed", reservation="Requested"),
        stop("c", "Tacos", booking_state="No booking needed", reservation="Walk-in"),
    ])
    assert [(c["stop_id"], c["kind"]) for c in found] == [("a", "booking"), ("b", "booking")]
    assert '"Sold out"' in found[0]["detail"]


def test_two_planned_stops_at_once_clash():
    found = plan_checks([stop("a", "Dinner", 20 * 60, 21 * 60 + 30), stop("b", "Show", 21 * 60, 22 * 60)])
    assert len(found) == 1 and found[0]["kind"] == "overlap"
    assert found[0]["detail"] == "Dinner (8:00pm–9:30pm) overlaps Show (9:00pm–10:00pm)."


def test_back_to_back_is_not_a_clash():
    assert plan_checks([stop("a", "Dinner", 20 * 60, 21 * 60), stop("b", "Bar", 21 * 60)]) == []


def test_an_optional_idea_only_clashes_once_it_is_booked():
    plan = stop("a", "Dinner", 20 * 60, 22 * 60)
    assert plan_checks([plan, stop("b", "Maybe a bar", 21 * 60, optional=True)]) == []
    found = plan_checks([plan, stop("b", "Handshake", 21 * 60, optional=True, booked=True)])
    assert [c["other"] for c in found] == ["Handshake"]


def test_a_vague_time_or_another_day_never_clashes():
    assert plan_checks([stop("a", "Dinner", 20 * 60), stop("b", "Evening walk", 20 * 60, exact=False)]) == []
    assert plan_checks([stop("a", "Dinner", 20 * 60), stop("b", "Dinner", 20 * 60, day="2026-10-27")]) == []


def test_the_researchs_hours_warnings_are_listed_with_its_sentence():
    warn = {**stop("a", "Templo Mayor"), "hours_check": {"state": "warning", "text": "Closes 16:30 but planned ~18:00"}}
    shut = {**stop("b", "Anahuacalli"), "hours_check": {"state": "closed", "text": "Not open Mon morning"}}
    fine = {**stop("c", "Lardo"), "hours_check": {"state": "open", "text": "Open"}}
    found = plan_checks([warn, shut, fine])
    assert [(c["stop_id"], c["kind"], c["severity"]) for c in found] == [("a", "hours", "warning"),
                                                                       ("b", "hours", "closed")]
    assert found[0]["detail"] == "Closes 16:30 but planned ~18:00"


def test_a_calendar_clash_is_listed_and_an_empty_one_is_not():
    clash = {**stop("a", "Anahuacalli"), "calendar_clash": "Sam's optional Zoom 11:00–12:00"}
    found = plan_checks([clash, {**stop("b", "Lardo"), "calendar_clash": ""}])
    assert [(c["stop_id"], c["kind"], c["detail"]) for c in found] == [
        ("a", "calendar", "Sam's optional Zoom 11:00–12:00")]
