"""The airport board (docs/specs/date-night.md): the status machine, the
date-filled booking links, targets derived from planned nights and stars,
Drop mode's outcomes, the Missed flow, history and metrics, and her board,
which is hers alone and never names a surprise.

The routes are called as the gate calls them, with the viewer set; the gate's
allow-list for them is in server/tests/test_partner_access.py.
"""

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import BoardTarget, PlannedNight, Restaurant, Scan
from app.routers import board as board_router
from app.services import board, booking_links, drop_alarms
from app.services.board import (
    BE_READY, BOOKED, CHECK_RULE, LIVE, MISSED, NOTIFY_ON, PLANNED, UPCOMING, status_of,
)
from core import access

# Torrisi (rolling, 30 days out, 10:00, Resy) drops Aug 25 for a night 35 days on.
NOW = datetime(2026, 8, 20, 12, 0)
NIGHT = NOW.date() + timedelta(days=35)
DROP = datetime(2026, 8, 25, 10, 0)


class her:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


@pytest.fixture
def at(monkeypatch):
    """Set the board's clock: `at(moment)`; NOW to begin with."""
    def move(moment):
        monkeypatch.setattr(board_router, "now_local", lambda: moment)
        monkeypatch.setattr(drop_alarms, "now_local", lambda: moment)
    move(NOW)
    return move


@pytest.fixture
def clean(db, at):
    made = []
    yield made
    db.rollback()
    for row in db.scalars(select(BoardTarget)).all():
        db.delete(row)
    for row in db.scalars(select(PlannedNight).where(PlannedNight.date >= NOW.date())).all():
        db.delete(row)
    for row in db.scalars(select(Scan).where(Scan.checked_by == "board-test")).all():
        db.delete(row)
    for rid in made:
        row = db.get(Restaurant, rid)
        if row is not None:
            db.delete(row)
    for row in db.scalars(select(Restaurant)).all():
        row.starred = False
        row.partner_starred = False
    db.commit()


def place(db, name="Torrisi"):
    return db.scalar(select(Restaurant).where(Restaurant.name == name))


def plan(db, night=NIGHT, name="Torrisi", **over):
    row = PlannedNight(date=night, restaurant_id=place(db, name).id, **over)
    db.add(row)
    db.commit()
    return row


def another(db, clean, name="Board Test Room", days_out=20, hour=9, url="https://resy.com/cities/new-york-ny/venues/board-test-room"):
    row = Restaurant(name=name, platform="resy", drop_type="rolling", days_out=days_out, drop_hour=hour,
                     drop_minute=0, booking_url=url, speed_tier=1)
    db.add(row)
    db.commit()
    clean.append(row.id)
    return row


def the_board(db):
    return board_router.get_board(db)


def target_of(db, name="Torrisi"):
    return next(t for t in the_board(db)["targets"] if t["restaurant_name"] == name)


def ref(t, **more):
    return dict(restaurant_id=t["restaurant_id"], drop_at=datetime.fromisoformat(t["drop_at"]), **more)


# ── The status machine ───────────────────────────────────────────────────────


class TestStatusOf:
    D = datetime(2026, 11, 21, 10, 0)

    @pytest.mark.parametrize("now,kw,want", [
        (D - timedelta(days=8), {}, PLANNED),
        (D - timedelta(days=7), {}, UPCOMING),
        (D - timedelta(minutes=16), {}, UPCOMING),
        (D - timedelta(minutes=15), {}, BE_READY),
        (D - timedelta(seconds=1), {}, BE_READY),
        (D, {}, LIVE),
        (D + timedelta(minutes=9, seconds=59), {}, LIVE),
        (D + timedelta(minutes=10), {}, MISSED),                       # nobody answered: gone after the drop
        (D - timedelta(days=3), {"rule_problem": "No release time on file."}, CHECK_RULE),
        (D - timedelta(days=30), {"rule_problem": "x"}, CHECK_RULE),
        (D - timedelta(minutes=5), {"rule_problem": "x"}, BE_READY),   # at T−15 the page beats the doubt
        (D + timedelta(minutes=1), {"outcome": "missed"}, MISSED),
        (D + timedelta(minutes=1), {"outcome": "booked"}, BOOKED),
        (D - timedelta(days=1), {"booked": True}, BOOKED),             # a confirmation email
        (D + timedelta(hours=2), {"outcome": "missed", "notify_on": True}, NOTIFY_ON),
        (D + timedelta(hours=2), {"outcome": "missed", "notify_on": True, "live_slots": True}, LIVE),
        (D - timedelta(days=9), {"live_slots": True}, LIVE),           # a live check found slots
        (D + timedelta(hours=2), {"outcome": "booked", "live_slots": True}, BOOKED),
    ])
    def test_the_table(self, now, kw, want):
        assert status_of(now, self.D, **kw) == want

    def test_no_drop_moment_is_a_rule_to_check(self):
        assert status_of(self.D, None) == CHECK_RULE

    def test_every_status_is_reachable(self):
        D = self.D
        seen = {status_of(D - timedelta(days=9), D), status_of(D - timedelta(days=2), D),
                status_of(D - timedelta(minutes=3), D), status_of(D, D), status_of(D, D, booked=True),
                status_of(D, D, outcome="missed"), status_of(D, D, outcome="missed", notify_on=True),
                status_of(D - timedelta(days=2), D, rule_problem="x")}
        assert seen == set(board.STATUSES)


class TestRuleProblem:
    def r(self, **over):
        base = dict(drop_type="rolling", drop_hour=10, days_out=30, link_status="ok", flag_note=None)
        base.update(over)
        return SimpleNamespace(**base)

    def test_a_sound_rule(self):
        assert board.rule_problem(self.r(), NOW) is None
        assert board.rule_problem(self.r(flag_note="Trackers disagree"), NOW) is None   # the card's ⚠, not a failed check

    def test_missing_pieces(self):
        assert board.rule_problem(self.r(drop_hour=None), NOW) == "No release time on file."
        assert board.rule_problem(self.r(days_out=None), NOW) == "No days out on file."
        assert board.rule_problem(self.r(drop_type="monthly_1", days_out=None), NOW) is None

    def test_a_failed_check(self):
        assert "failed" in board.rule_problem(self.r(link_status="dead (live check): Resy doesn't know"), NOW)

    def test_unverified_for_sixty_days(self):
        assert board.rule_problem(self.r(), NOW, NOW - timedelta(days=59)) is None
        assert board.rule_problem(self.r(), NOW, NOW - timedelta(days=61)) == "Release rule last verified Sat Jun 20."
        assert board.rule_problem(self.r(), NOW, None) is None   # never verified is not flagged


def test_window_labels():
    assert board.window_label("18:00", "20:00") == "6:00–8:00pm"
    assert board.window_label("19:00", "21:30") == "7:00–9:30pm"
    assert board.window_label("11:30", "13:00") == "11:30am–1:00pm"
    assert board.window_label("bad", "20:00") == ""
    assert board.valid_window("18:00", "20:00") and not board.valid_window("20:00", "18:00")


@pytest.mark.parametrize("day,want", [
    (date(2026, 11, 14), ("Fall", date(2026, 9, 1))),
    (date(2026, 12, 3), ("Winter", date(2026, 12, 1))),
    (date(2027, 2, 28), ("Winter", date(2026, 12, 1))),
    (date(2026, 3, 1), ("Spring", date(2026, 3, 1))),
    (date(2026, 8, 31), ("Summer", date(2026, 6, 1))),
])
def test_seasons(day, want):
    assert board.season_of(day) == want


# ── Date-filled links ────────────────────────────────────────────────────────


class TestFilledLinks:
    def test_resy_venue_page_gets_date_and_seats(self):
        url, filled = booking_links.filled_link("https://resy.com/cities/new-york-ny/venues/torrisi",
                                                date(2026, 11, 22), 2)
        assert (url, filled) == ("https://resy.com/cities/new-york-ny/venues/torrisi?date=2026-11-22&seats=2", True)

    def test_an_old_date_on_the_saved_link_is_replaced(self):
        url, _ = booking_links.filled_link("https://resy.com/cities/ny/venues/lilia?date=2025-01-01&seats=4#x",
                                           date(2026, 11, 22), 3)
        assert url == "https://resy.com/cities/ny/venues/lilia?date=2026-11-22&seats=3"

    def test_opentable_gets_covers_and_date_time(self):
        url, filled = booking_links.filled_link("https://www.opentable.com/r/lartusi-new-york", date(2026, 11, 22), 2, "19:00")
        assert filled and url == "https://www.opentable.com/r/lartusi-new-york?covers=2&dateTime=2026-11-22T19%3A00"

    def test_an_old_style_opentable_link_keeps_its_restaurant(self):
        url, filled = booking_links.filled_link("https://www.opentable.com/restref/client/?rid=1234", date(2026, 11, 22), 4, "18:30")
        assert filled and "rid=1234" in url and "covers=4" in url and "dateTime=2026-11-22T18%3A30" in url

    @pytest.mark.parametrize("url", [
        "https://www.exploretock.com/atomix",                         # no verified format: opens as saved
        "https://www.sevenrooms.com/reservations/kochi",
        "https://resy.com/cities/new-york-ny/search?query=lilia",     # a search page, not a venue
        "https://example.com/book",
    ])
    def test_everything_else_opens_as_saved(self, url):
        assert booking_links.filled_link(url, date(2026, 11, 22), 2) == (url, False)

    def test_no_link(self):
        assert booking_links.filled_link(None, date(2026, 11, 22), 2) == (None, False)

    def test_labels(self):
        assert booking_links.open_label("https://resy.com/cities/ny/venues/x") == "Open in Resy"
        assert booking_links.open_label("https://example.com") == "Open the booking page"


# ── The board ────────────────────────────────────────────────────────────────


class TestTargets:
    def test_a_planned_night_is_a_target_with_a_filled_link(self, db, clean):
        plan(db)
        t = target_of(db)
        assert t["nights"] == [{"date": NIGHT.isoformat(), "label": "Thu Sep 24"}] and t["planned"]
        assert t["drop_at"] == DROP.isoformat() and t["drop_label"] == "Tue Aug 25 at 10:00am"
        assert (t["status"], t["status_label"]) == (UPCOMING, "Upcoming")
        assert (t["party"], t["window_label"]) == (2, "6:00–8:00pm")
        assert t["link"] == {"date": NIGHT.isoformat(), "label": "Thu Sep 24", "filled": True,
                             "url": "https://resy.com/cities/new-york-ny/venues/torrisi?date=2026-09-24&seats=2"}
        assert t["open_label"] == "Open in Resy"

    def test_a_star_is_a_target_and_the_next_drop_card_leads(self, db, clean):
        place(db).starred = True
        db.commit()
        whole = the_board(db)
        names = {t["restaurant_name"] for t in whole["targets"]}
        assert "Torrisi" in names
        assert whole["next"]["seconds_until"] > 0
        # A target whose drop was this morning stays listed; the card leads with the next one to come.
        ahead = [t["drop_at"] for t in whole["targets"] if t["drop_at"] > NOW.isoformat()]
        assert whole["next"]["drop_at"] == min(ahead)

    def test_the_status_moves_with_the_clock(self, db, clean, at):
        plan(db)
        for moment, want in ((DROP - timedelta(days=8), PLANNED), (DROP - timedelta(minutes=10), BE_READY),
                             (DROP + timedelta(minutes=5), LIVE), (DROP + timedelta(minutes=11), MISSED)):
            at(moment)
            assert target_of(db)["status"] == want, moment

    def test_a_fresh_live_check_with_slots_is_live(self, db, clean):
        plan(db)
        db.add(Scan(date=NIGHT, restaurant_id=place(db).id, result="open", checked_at=NOW - timedelta(minutes=30),
                    checked_by="board-test"))
        db.commit()
        assert target_of(db)["status"] == LIVE

    def test_a_dead_link_is_a_rule_to_check(self, db, clean):
        row = another(db, clean)
        row.link_status = "dead (live check): Resy doesn't know this page"
        plan(db, name=row.name, night=NOW.date() + timedelta(days=30))
        assert target_of(db, row.name)["status"] == CHECK_RULE

    def test_nights_are_listed_with_winnable_counts(self, db, clean):
        plan(db)
        nights = the_board(db)["nights"]
        mine = next(n for n in nights if n["date"] == NIGHT.isoformat())
        assert mine["winnable"] >= 1 and mine["free"] and mine["week_of"] == "2026-09-20"

    def test_a_booked_night_shows_booked(self, db, clean):
        plan(db, status="confirmed", reservation_time="19:30")
        t = target_of(db)
        assert t["status"] == BOOKED and t["answered"]
        assert the_board(db)["next"] is None or the_board(db)["next"]["restaurant_name"] != "Torrisi"


class TestEdits:
    def test_the_window_and_party_are_kept(self, db, clean):
        plan(db)
        t = target_of(db)
        out = board_router.edit_target(board_router.TargetEdit(**ref(t, party=4, window_start="19:00",
                                                                     window_end="21:30")), db)
        assert (out["party"], out["window_label"]) == (4, "7:00–9:30pm")
        assert out["link"]["url"].endswith("seats=4")

    def test_a_backwards_window_is_refused(self, db, clean):
        plan(db)
        with pytest.raises(HTTPException) as err:
            board_router.edit_target(board_router.TargetEdit(**ref(target_of(db), window_start="21:00",
                                                                   window_end="19:00")), db)
        assert err.value.status_code == 422

    def test_skip_and_undo(self, db, clean):
        plan(db)
        t = target_of(db)
        board_router.edit_target(board_router.TargetEdit(**ref(t, skipped=True)), db)
        whole = the_board(db)
        assert t["key"] not in [x["key"] for x in whole["targets"]]
        assert t["key"] in [x["key"] for x in whole["skipped"]]
        board_router.edit_target(board_router.TargetEdit(**ref(t, skipped=False)), db)
        assert t["key"] in [x["key"] for x in the_board(db)["targets"]]

    def test_a_drop_not_on_the_board(self, db, clean):
        with pytest.raises(HTTPException) as err:
            board_router.edit_target(board_router.TargetEdit(restaurant_id=place(db).id, drop_at=DROP, party=3), db)
        assert err.value.status_code == 404


class TestDropModeOutcomes:
    def test_missed_offers_at_most_three_next_steps_and_keeps_what_was_entered(self, db, clean, at):
        plan(db)
        later = another(db, clean)                     # 20 days out at 9:00: drops Sep 4 for the same night
        later.starred = True
        db.commit()
        t = target_of(db)
        board_router.edit_target(board_router.TargetEdit(**ref(t, party=3, window_start="19:00", window_end="21:00")), db)
        at(DROP + timedelta(minutes=1))
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed", gone_at="10:00:41")), db)
        steps = out["next_steps"]
        assert out["target"]["status"] == MISSED and out["target"]["gone_at"] == "10:00:41"
        assert (out["target"]["party"], out["target"]["window_label"]) == (3, "7:00–9:00pm")   # everything entered stays
        assert 1 <= len(steps) <= 3
        assert [s["kind"] for s in steps] == ["notify", "next_drop", "fallback"]
        assert steps[0]["url"] == "https://resy.com/cities/new-york-ny/venues/torrisi?date=2026-09-24&seats=3"
        assert steps[0]["label"] == "Turn on Resy Notify for Thu Sep 24, 7:00–9:00pm"
        assert steps[1]["label"] == "Next drop for Thu Sep 24: Board Test Room, Fri Sep 4 at 9:00am"

    def test_notify_on_after_a_miss_and_off_again(self, db, clean, at):
        plan(db)
        t = target_of(db)
        with pytest.raises(HTTPException) as err:
            board_router.set_notify(board_router.Notify(**ref(t)), db)
        assert err.value.status_code == 409                      # nothing to be notified of yet
        at(DROP + timedelta(minutes=2))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
        assert board_router.set_notify(board_router.Notify(**ref(t)), db)["status"] == NOTIFY_ON
        at(DROP + timedelta(days=5))                              # still on the board while watching
        assert target_of(db)["status"] == NOTIFY_ON
        assert board_router.set_notify(board_router.Notify(**ref(t, on=False)), db)["status"] == MISSED

    def test_booked_asks_the_time_and_books_the_night(self, db, clean, at):
        night = plan(db)
        t = target_of(db)
        at(DROP + timedelta(seconds=40))
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", booked_time="19:30")), db)
        assert out["target"]["status"] == BOOKED and out["target"]["booked_time"] == "19:30"
        assert out["next_steps"] == [] and out["message"] == "Booked Torrisi for Thu Sep 24."
        db.refresh(night)
        assert (night.status, night.reservation_time) == ("confirmed", "19:30")

    def test_booked_from_a_star_plans_the_night(self, db, clean, at):
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        made = db.scalar(select(PlannedNight).where(PlannedNight.date == night))
        assert made is not None and made.status == "confirmed" and made.restaurant_id == place(db).id

    def test_another_plan_on_that_night_is_left_alone(self, db, clean, at):
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
        board_router.set_notify(board_router.Notify(**ref(t)), db)
        other = PlannedNight(date=night, custom_name="Dinner at home")
        db.add(other)
        db.commit()
        # Watching keeps the drop on the board after the night was planned elsewhere; a
        # cancellation booked then leaves that plan as it is and says so.
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        assert "already has another plan" in out["message"]
        db.refresh(other)
        assert other.custom_name == "Dinner at home" and other.status == "planned" and other.restaurant_id is None

    def test_a_night_the_drop_is_not_for(self, db, clean):
        plan(db)
        with pytest.raises(HTTPException) as err:
            board_router.record_outcome(board_router.Outcome(**ref(target_of(db), outcome="booked",
                                                                    night=NIGHT + timedelta(days=1))), db)
        assert err.value.status_code == 422

    def test_an_answer_is_taken_back(self, db, clean, at):
        plan(db)
        t = target_of(db)
        at(DROP + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        assert out["target"]["status"] == LIVE and not out["target"]["answered"]

    def test_undo_of_booked_takes_back_the_night_it_made(self, db, clean, at):
        """2026-11-15: Undo cleared the answer and left the night it had
        planned and confirmed, so the board still said Booked."""
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night,
                                                                booked_time="19:00")), db)
        assert db.scalar(select(PlannedNight).where(PlannedNight.date == night)) is not None
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.expire_all()
        assert db.scalar(select(PlannedNight).where(PlannedNight.date == night)) is None
        assert out["target"]["status"] == LIVE and not out["target"]["answered"]
        assert target_of(db)["status"] == LIVE

    @pytest.mark.parametrize("since", ("moved", "another night under its id"))
    def test_undo_of_booked_leaves_a_night_that_is_no_longer_that_one(self, db, clean, at, since):
        """Review of 2026-12-24, 2.4: Undo went by the id alone."""
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        held = db.scalar(select(PlannedNight).where(PlannedNight.date == night))
        if since == "moved":
            held.date = night + timedelta(days=40)
        else:
            held.created_at = held.created_at + timedelta(hours=1)
        db.commit()
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.expire_all()
        assert db.get(PlannedNight, held.id).status == "confirmed"

    def test_undo_of_booked_puts_a_planned_night_back_as_it_was(self, db, clean, at):
        night = plan(db, notes="window seat")
        t = target_of(db)
        at(DROP + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", booked_time="19:30")), db)
        db.refresh(night)
        assert (night.status, night.reservation_time) == ("confirmed", "19:30")
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.refresh(night)
        assert (night.status, night.reservation_time, night.notes) == ("planned", None, "window seat")
        assert out["target"]["status"] == LIVE and not out["target"]["answered"]

    def test_booked_then_missed_takes_back_the_night_too(self, db, clean, at):
        night = plan(db)
        t = target_of(db)
        at(DROP + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", booked_time="19:30")), db)
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
        db.refresh(night)
        assert (night.status, night.reservation_time) == ("planned", None)


class TestOneBookedNightIsNotTheMonth:
    """2026-11-15: one booked night of a monthly release marked the whole
    release Booked, answered, off `next`, and Drop mode never opened for the
    month's other nights."""

    def monthly(self, db):
        place(db, "Le Bernardin").starred = True
        db.commit()
        t = target_of(db, "Le Bernardin")
        assert len(t["nights"]) > 2, "a monthly release opens many nights"
        return t

    def test_the_release_stays_open_for_its_other_nights(self, db, clean):
        t = self.monthly(db)
        booked_night = date.fromisoformat(t["nights"][1]["date"])
        plan(db, booked_night, name="Le Bernardin", status="confirmed", reservation_time="20:00")
        whole = the_board(db)
        after = next(x for x in whole["targets"] if x["key"] == t["key"])
        assert after["status"] != BOOKED and not after["answered"]
        assert [n["date"] for n in after["booked_nights"]] == [booked_night.isoformat()]
        assert booked_night.isoformat() not in [n["date"] for n in after["nights"]]
        assert len(after["nights"]) == len(t["nights"]) - 1
        by_night = {n["date"]: n for n in whole["nights"]}
        assert by_night[booked_night.isoformat()]["booked"] is True
        other = t["nights"][0]["date"]
        assert by_night[other]["booked"] is False and by_night[other]["winnable"] >= 1
        assert whole["next"] is not None

    def test_a_booked_answer_marks_only_its_night_on_the_nights(self, db, clean, at):
        t = self.monthly(db)
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        night = date.fromisoformat(t["nights"][0]["date"])
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        by_night = {n["date"]: n for n in the_board(db)["nights"]}
        assert by_night[night.isoformat()]["booked"] is True
        assert by_night[t["nights"][1]["date"]]["booked"] is False


class TestHistory:
    def test_attempts_and_the_numbers(self, db, clean, at):
        plan(db)
        t = target_of(db)
        at(DROP + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed", gone_at="10:00:41")), db)
        rid = place(db).id
        for days, gone in ((1, "10:00:12"), (2, "10:03:00")):
            db.add(BoardTarget(person="owner", restaurant_id=rid, drop_at=DROP + timedelta(days=days),
                               nights='["2026-09-25"]', outcome="missed", gone_at=gone))
        db.add(BoardTarget(person="owner", restaurant_id=rid, drop_at=DROP + timedelta(days=3),
                           nights='["2026-09-26"]', outcome="booked", outcome_night=date(2026, 9, 26), booked_time="20:00"))
        db.add(BoardTarget(person="partner", restaurant_id=rid, drop_at=DROP + timedelta(days=4),
                           nights='["2026-09-27"]', outcome="booked"))            # hers: not in his history
        db.add(PlannedNight(date=date(2026, 8, 28), custom_name="Dinner", status="confirmed"))
        db.add(PlannedNight(date=date(2026, 8, 29), custom_name="Surprise", status="confirmed", surprise=True))
        db.commit()
        out = board_router.get_history(db)
        assert [a["outcome"] for a in out["attempts"]] == ["booked", "missed", "missed", "missed"]
        assert out["attempts"][0]["night_label"] == "Sat Sep 26" and out["attempts"][0]["booked_time"] == "20:00"
        assert out["metrics"]["date_nights_line"] == "2 date nights this month"
        assert out["metrics"]["tables_line"] == "Tables booked this summer: 1"
        assert out["patterns"] == [{"restaurant_id": rid, "restaurant_name": "Torrisi",
                                    "line": "Torrisi: gone in under a minute, 2 of 3"}]
        assert "rate" not in str(out).lower() and "streak" not in str(out).lower()
        with her():
            hers = board_router.get_history(db)
        assert [a["outcome"] for a in hers["attempts"]] == ["booked"]
        assert hers["metrics"]["date_nights_this_month"] == 1        # the surprise is his alone


# ── Hers ─────────────────────────────────────────────────────────────────────


class TestHerBoardIsHers:
    def test_his_star_is_not_hers_and_hers_is(self, db, clean):
        place(db).starred = True
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        with her():
            names = {t["restaurant_name"] for t in the_board(db)["targets"]}
        assert "Chez Ma Tante" in names and "Torrisi" not in names

    def test_her_star_on_a_surprise_restaurant_stays_on_her_board_but_its_night(self, db, clean):
        """Rewritten 2026-11-15: this asserted Torrisi vanished from her board,
        which was the surprise told. Her star's drops stay; the surprise's night,
        its notes and its drop are not hers."""
        place(db).partner_starred = True
        db.commit()
        with her():
            before = [t["key"] for t in the_board(db)["targets"]]
        plan(db, surprise=True, notes="the ring")
        with her():
            whole = the_board(db)
            hist = board_router.get_history(db)
        text = str(whole) + str(hist)
        assert "Torrisi" in text and "ring" not in text
        assert NIGHT.isoformat() not in [n["date"] for n in whole["nights"]]
        assert NIGHT.isoformat() not in [n["date"] for t in whole["targets"] for n in t["nights"]]
        surprise_drop = board.key_of(place(db).id, DROP)
        assert [t["key"] for t in whole["targets"]] == [k for k in before if k != surprise_drop]
        # His board does carry the night: the check above is not vacuous.
        assert NIGHT.isoformat() in str(the_board(db))

    def test_a_surprise_night_is_not_one_of_her_nights(self, db, clean):
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        with her():
            before = [n["date"] for n in the_board(db)["nights"]]
        night = date.fromisoformat(before[0])
        db.add(PlannedNight(date=night, custom_name="Le Bernardin", surprise=True))
        db.commit()
        with her():
            after = the_board(db)
        assert night.isoformat() not in [n["date"] for n in after["nights"]]
        assert "Bernardin" not in str(after)

    def test_she_cannot_answer_a_drop_of_his(self, db, clean):
        place(db).starred = True
        db.commit()
        t = target_of(db)
        with her():
            with pytest.raises(HTTPException) as err:
                board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
        assert err.value.status_code == 404

    def test_her_answer_is_hers_and_his_is_his(self, db, clean, at):
        plan(db)                                        # an ordinary night: a target for both
        t = target_of(db)
        at(DROP + timedelta(minutes=1))
        with her():
            board_router.record_outcome(board_router.Outcome(**ref(t, outcome="missed")), db)
            assert target_of(db)["status"] == MISSED
        assert target_of(db)["status"] == LIVE and not target_of(db)["answered"]
        rows = db.scalars(select(BoardTarget)).all()
        assert [(r.person, r.outcome) for r in rows] == [("partner", "missed")]

    def test_she_never_books_over_a_surprise(self, db, clean, at):
        """Her drop for a night that is (or became) his surprise is refused, naming nothing."""
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        with her():
            t = target_of(db, "Chez Ma Tante")
        night = date.fromisoformat(t["nights"][0]["date"])
        db.add(PlannedNight(date=night, custom_name="Le Bernardin", surprise=True))
        db.commit()
        with her():
            with pytest.raises(HTTPException) as err:
                board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        assert err.value.status_code in (404, 409, 422) and "Bernardin" not in str(err.value.detail)


def test_moments_go_out_as_utc_instants():
    assert board.utc_iso(datetime(2026, 11, 21, 10, 0)) == "2026-11-21T15:00:00.000Z"        # EST
    assert board.utc_iso(datetime(2026, 8, 25, 10, 0, 0, 250000)) == "2026-08-25T14:00:00.250Z"  # EDT
    assert board.utc_iso(datetime(2026, 3, 8, 3, 30)) == "2026-03-08T07:30:00.000Z"          # the morning clocks go forward


# ── The review of 2026-11-15 ─────────────────────────────────────────────────


class TestReviewNov15:
    def _hers(self, db, at):
        place(db, "Chez Ma Tante").partner_starred = True
        db.commit()
        with her():
            t = target_of(db, "Chez Ma Tante")
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        return t, date.fromisoformat(t["nights"][0]["date"])

    def test_a_cancelled_surprise_does_not_block_her_booked_and_undo_puts_it_back(self, db, clean, at):
        """A surprise he called off is a free evening to her drops, so her
        Booked there went to a 409 (BRIEF, 2026-11-15). Now it books, wiped of
        what the row was, and her Undo puts his row back as it was."""
        t, night = self._hers(db, at)
        gone = PlannedNight(date=night, custom_name="Le Bernardin", notes="the ring", surprise=True,
                            status="cancelled")
        db.add(gone)
        db.commit()
        with her():
            out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night,
                                                                          booked_time="19:30")), db)
            mine = board_router.get_board(db)
        assert out["message"].startswith("Booked Chez Ma Tante")
        db.refresh(gone)
        assert (gone.status, gone.surprise, gone.custom_name, gone.notes) == ("confirmed", False, None, None)
        assert gone.restaurant_id == place(db, "Chez Ma Tante").id
        assert "ring" not in str(mine) and "Bernardin" not in str(mine)
        with her():
            board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.refresh(gone)
        assert (gone.status, gone.surprise, gone.custom_name, gone.notes) == (
            "cancelled", True, "Le Bernardin", "the ring")

    def _over_one_with_an_event(self, db, at):
        """Her Booked on a called-off surprise's evening, whose event is on his calendar."""
        t, night = self._hers(db, at)
        made = datetime(2026, 8, 1, 9, 30, 15, 250)
        row = PlannedNight(date=night, custom_name="Le Bernardin", surprise=True, status="cancelled",
                           calendar_event_id="evt-old", calendar_id="cal-old", created_at=made)
        db.add(row)
        db.commit()
        with her():
            board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night,
                                                                    booked_time="19:30")), db)
        db.expire_all()
        return t, row, made

    def test_her_booked_there_is_a_night_of_its_own_and_undo_puts_the_event_back(self, db, clean, at):
        t, row, made = self._over_one_with_an_event(db, at)
        assert (row.calendar_event_id, row.calendar_id) == (None, None) and row.created_at > made
        with her():
            board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.expire_all()
        assert (row.calendar_event_id, row.calendar_id, row.created_at) == ("evt-old", "cal-old", made)
        assert (row.status, row.surprise, row.custom_name) == ("cancelled", True, "Le Bernardin")

    def test_undo_leaves_that_night_when_it_has_a_hold_of_its_own_since(self, db, clean, at):
        t, row, _ = self._over_one_with_an_event(db, at)
        row.calendar_event_id = "evt-new"
        db.commit()
        with her():
            board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.expire_all()
        assert (row.calendar_event_id, row.status, row.surprise) == ("evt-new", "confirmed", False)

    def test_a_refused_booked_is_not_saved(self, db, clean, at):
        """The 409 came after the outcome was committed: her board and the
        season's count showed a booking that was refused."""
        rid = place(db, "Chez Ma Tante").id
        night = NOW.date() + timedelta(days=10)
        drop = NOW - timedelta(days=2)
        db.add(BoardTarget(person="partner", restaurant_id=rid, drop_at=drop,
                           nights='["{}"]'.format(night.isoformat()), outcome="missed", notify_on_at=NOW))
        db.add(PlannedNight(date=night, custom_name="Le Bernardin", surprise=True))
        db.commit()
        with her():
            with pytest.raises(HTTPException) as err:
                board_router.record_outcome(board_router.Outcome(
                    restaurant_id=rid, drop_at=drop, outcome="booked", night=night), db)
        assert err.value.status_code in (409, 422) and "Bernardin" not in str(err.value.detail)
        db.rollback()
        assert db.scalars(select(BoardTarget).where(BoardTarget.outcome == "booked")).all() == []

    def test_a_booking_resyncs_his_alarms(self, db, clean, at, monkeypatch):
        """A night booked stops being chased; his calendar's alarms for it
        stayed until the six-hourly sync."""
        calls = []
        monkeypatch.setattr(drop_alarms, "after_change", lambda: calls.append(1))
        plan(db)
        t = target_of(db)
        at(DROP + timedelta(seconds=40))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", booked_time="19:30")), db)
        assert calls

    def test_her_frozen_row_does_not_light_up_for_a_surprise_night(self, db, clean, at):
        """Her Missed-with-Notify row keeps its nights; his surprise there that
        evening, live-checked, turned her row Live for the Busy date."""
        rid = place(db, "Chez Ma Tante").id
        night = NOW.date() + timedelta(days=10)
        db.add(BoardTarget(person="partner", restaurant_id=rid, drop_at=NOW - timedelta(days=2),
                           nights='["{}"]'.format(night.isoformat()), outcome="missed", notify_on_at=NOW))
        db.add(Scan(date=night, restaurant_id=rid, result="open", checked_by="board-test",
                    checked_at=NOW - timedelta(minutes=30)))
        db.add(PlannedNight(date=night, restaurant_id=rid, surprise=True))
        db.commit()
        with her():
            whole = the_board(db)
        assert LIVE not in [t["status"] for t in whole["targets"] + whole["skipped"]]
        assert night.isoformat() not in str(whole)

    def test_a_window_start_after_the_default_end_is_refused(self, db, clean):
        plan(db)
        t = target_of(db)
        with pytest.raises(HTTPException) as err:
            board_router.edit_target(board_router.TargetEdit(**ref(t, window_start="21:00")), db)
        assert err.value.status_code == 422

    def test_undo_keeps_a_created_night_that_gained_a_hold(self, db, clean, at):
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        made = db.scalar(select(PlannedNight).where(PlannedNight.date == night))
        made.calendar_event_id = "evt-hold"
        db.commit()
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        assert db.scalar(select(PlannedNight).where(PlannedNight.date == night)) is not None


class TestReviewNov20Second:
    def test_his_booked_over_a_cancelled_surprise_starts_the_night_fresh(self, db, clean, at):
        """His Booked over his cancelled surprise kept surprise=True and the old
        name, notes and time, so the night he meant to share read "Busy" to her
        (second review of 2026-11-20, M2). It now starts fresh, as a plan over
        one does, and Undo puts the cancelled row back as it was."""
        place(db).starred = True
        db.commit()
        t = target_of(db)
        night = date.fromisoformat(t["nights"][0]["date"])
        at(datetime.fromisoformat(t["drop_at"]) + timedelta(minutes=1))
        gone = PlannedNight(date=night, custom_name="Le Bernardin", notes="corner table", surprise=True,
                            status="cancelled", reservation_time="20:00")
        db.add(gone)
        db.commit()
        out = board_router.record_outcome(board_router.Outcome(**ref(t, outcome="booked", night=night)), db)
        assert out["message"].startswith("Booked Torrisi")
        db.refresh(gone)
        assert (gone.status, gone.surprise, gone.custom_name, gone.notes, gone.reservation_time) == (
            "confirmed", False, None, None, None)
        assert gone.restaurant_id == place(db).id
        with her():
            # The night is hers to see, not a locked "Busy".
            assert board_router.viewer.night(gone) is gone
        board_router.record_outcome(board_router.Outcome(**ref(t, outcome=None)), db)
        db.refresh(gone)
        assert (gone.status, gone.surprise, gone.custom_name, gone.notes, gone.reservation_time) == (
            "cancelled", True, "Le Bernardin", "corner table", "20:00")
