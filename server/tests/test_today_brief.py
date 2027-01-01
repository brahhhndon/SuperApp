"""The briefing that ends, the lead card and the shutdown
(server/today_brief.py), and what each person told Today
(server/today_store.py), without the app. The endpoint is covered in
test_merged.py and the partner's view in test_partner_access.py."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from server import today_brief as tb
from server import today_store

NY = timezone(timedelta(hours=-5))
DAY = date(2026, 11, 14)
TOMORROW = DAY + timedelta(days=1)


def now(hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, 14, h, m, tzinfo=NY)


def a_day(night=None, meals=(), saved=(), stops=(), warnings=()):
    return {"dining": {"planned": night, "block": None}, "kitchen": {"meals": list(meals)},
            "city": {"saved": list(saved)}, "trip": {"stops": list(stops), "warnings": list(warnings), "name": "Lisbon"}}


LILIA = {"id": 7, "date": "2026-11-14", "name": "Lilia", "status": "planned", "time": "20:00", "notes": "", "surprise": False}
# The partner's view of his surprise (seen.night_view).
BUSY = {"id": 9, "date": "2026-11-14", "name": "Busy", "status": "confirmed", "time": None, "notes": "",
        "surprise": False, "locked": True}
DROP = {"id": "drop:3:2026-11-14T10:00:00-05:00", "level": "today", "section": "dining",
        "title": "Torrisi releases tables at 10:00am", "detail": "Resy, 30 days out", "at": "2026-11-14T10:00:00-05:00"}


def build(day=None, minute=8 * 60, attention=None, built=None, missing=None, nights=(), saved=(), skipped=False):
    return tb.candidates(today=DAY, minute=minute, day=day or a_day(), attention=attention, built=built or {},
                         missing_today=missing, upcoming_nights=list(nights), upcoming_saved=list(saved),
                         shutdown_skipped=skipped)


class TestTheCards:
    def test_a_table_release_is_top_of_mind_with_its_countdown(self):
        cards = build(attention={"items": [DROP]}, minute=9 * 60 + 20)
        (c,) = cards
        assert c["id"] == DROP["id"] and c["slot"] == "top" and c["kind"] == "release"
        assert c["facts"] == "10:00am · in 40 min" and c["action"]["label"] == "Book"

    def test_tonight_unconfirmed_gets_a_confirm(self):
        (c,) = build(day=a_day(night=LILIA))
        assert c["headline"] == "Tonight at Lilia isn't confirmed"
        assert c["primary"] == {"label": "Confirm", "op": "confirm-night", "night": 7}

    def test_a_show_during_dinner_is_a_clash_and_one_after_is_not(self):
        clash = build(day=a_day(night={**LILIA, "status": "confirmed"},
                                saved=[{"title": "Jazz", "time": "20:30", "venue": "Smalls"}]))
        assert [c["kind"] for c in clash] == ["clash"]
        assert "during dinner at Lilia" in clash[0]["why"]
        assert build(day=a_day(night={**LILIA, "status": "confirmed"}, saved=[{"title": "Late", "time": "22:30"}])) == []

    def test_missing_ingredients_for_tonights_meal(self):
        missing = {"items": [{"item": "2 lb short ribs", "forMeals": ["Short ribs"]},
                             {"item": "1 bottle red wine", "forMeals": ["Short ribs"]},
                             {"item": "thyme", "forMeals": ["Short ribs"]}, {"item": "shallots", "forMeals": ["Short ribs"]}]}
        (c,) = build(day=a_day(meals=[{"title": "Short ribs"}]), missing=missing)
        assert c["headline"] == "4 things to buy for Short ribs"
        assert c["why"] == "2 lb short ribs, 1 bottle red wine, thyme and 1 more"

    def test_needs_you_now_and_today_but_never_fyi(self):
        cards = build(attention={"items": [
            {"id": "trip:s1:2026-11-14:book", "level": "now", "section": "trip", "title": "Book today: Ramiro",
             "actions": [{"label": "Open", "href": "/trip#plan"}]},
            {"id": "job:x", "level": "fyi", "section": "schedules", "title": "A job is failing"}]})
        (c,) = cards
        assert c["kind"] == "needs-trip" and c["score"] == 95 and c["action"]["href"] == "/trip#plan"

    def test_looking_ahead_one_anticipation_and_the_next_plan(self):
        built = {"synced": True, "trip": {"name": "Lisbon", "start": "2026-11-26", "end": "2026-12-02"},
                 "counts": {"to_book": 2}}
        cards = build(built=built, nights=[{**LILIA, "id": 8, "date": "2026-11-20", "status": "confirmed"}],
                      saved=[{"date": "2026-11-17", "title": "Jazz", "time": "21:00", "venue": "Smalls"}])
        assert [(c["slot"], c["headline"]) for c in cards] == [
            ("ahead", "Lisbon in 12 days"), ("ahead", "Fri: Lilia"), ("ahead", "Tue: Jazz")]
        brief = tb.triaged(cards, [], DAY)
        assert [c["headline"] for c in brief["ahead"]] == ["Lisbon in 12 days", "Fri: Lilia"]

    def test_a_trip_more_than_30_days_out_is_not_anticipated_yet(self):
        built = {"synced": True, "trip": {"name": "Tokyo", "start": "2027-01-20"}}
        assert build(built=built) == []

    def test_a_skipped_shutdown_is_the_first_card(self):
        cards = build(day=a_day(night=LILIA), skipped=True)
        brief = tb.triaged(cards, [], DAY)
        assert brief["top"][0]["id"] == "shutdown:2026-11-13"

    def test_headlines_and_why_lines_keep_their_lengths(self):
        long = {**DROP, "title": "X" * 90, "detail": "Y" * 200}
        (c,) = build(attention={"items": [long]})
        assert len(c["headline"]) <= 60 and len(c["why"]) <= 120


class TestASurpriseForHer:
    def test_her_locked_night_makes_no_card_and_no_clash(self):
        cards = build(day=a_day(night=BUSY, saved=[{"title": "Jazz", "time": "20:00"}]),
                      nights=[{**BUSY, "date": "2026-11-18"}])
        assert cards == []

    def test_tomorrow_says_the_evening_is_taken(self):
        preview = tb.tomorrow_preview(a_day(night={**BUSY, "date": "2026-11-15"}), TOMORROW)
        assert preview["lines"] == ["Evening taken"]
        assert "Busy" not in str(preview)

    def test_her_lead_and_shutdown_name_nothing(self):
        lead = tb.lead("evening", now=now("18:00"), today_items=[], drop=None, day=a_day(night=BUSY),
                       missing_today=None, tomorrow_items=[])
        assert lead["title"] == "Evening taken"
        out = tb.shutdown(minute=18 * 60, today_items=tb.items(a_day(night=BUSY), [], now("18:00")), brief={"total": 0},
                          tomorrow=a_day(night=BUSY), tomorrow_items=[], missing_tomorrow=None, list_exists=True,
                          done_at=None)
        assert out["dinner"] == {"kind": "taken", "title": "Evening taken"}
        assert "Busy" not in str(out)


class TestTriage:
    def rows(self, *entries):
        return [{"card_id": c, "day": d, "action": a, "kind": k, "reason": ""} for c, d, a, k in entries]

    def test_done_and_dismissed_today_fold_into_handled(self):
        cards = build(day=a_day(night=LILIA), attention={"items": [DROP]})
        brief = tb.triaged(cards, self.rows((DROP["id"], "2026-11-14", "done", "release")), DAY)
        assert [c["id"] for c in brief["top"]] == ["confirm:7"]
        assert brief["handled"][0]["state"] == "done"
        assert (brief["total"], brief["handled_count"]) == (2, 1)

    def test_dismissed_in_the_last_week_stays_away_and_older_comes_back(self):
        cards = build(day=a_day(night=LILIA))
        assert tb.triaged(cards, self.rows(("confirm:7", "2026-11-10", "dismiss", "confirm")), DAY)["top"] == []
        assert tb.triaged(cards, self.rows(("confirm:7", "2026-11-06", "dismiss", "confirm")), DAY)["top"] != []

    def test_less_like_this_ranks_the_kind_lower(self):
        cards = build(day=a_day(night=LILIA), attention={"items": [DROP]})
        assert tb.triaged(cards, [], DAY)["top"][0]["kind"] == "release"
        rows = self.rows(("drop:other", "2026-11-12", "less", "release"), ("drop:more", "2026-11-11", "less", "release"))
        assert tb.triaged(cards, rows, DAY)["top"][0]["kind"] == "confirm"

    def test_at_most_three_on_top(self):
        cards = [tb.card("c{}".format(i), "k", "today", "Card {}".format(i), score=i) for i in range(5)]
        brief = tb.triaged(cards, [], DAY)
        assert [c["id"] for c in brief["top"]] == ["c4", "c3", "c2"]

    def test_zero_cards_says_nothing_needs_you(self):
        assert tb.triaged([], [], DAY)["empty"] == "Nothing needs you today."


class TestTheDay:
    def test_items_in_clock_order_with_the_untimed_after(self):
        found = tb.items(a_day(night={**LILIA, "status": "confirmed"}, meals=[{"title": "Leftovers"}],
                               saved=[{"title": "Matinee", "time": "2:00 PM", "venue": "Film Forum"}]),
                         [DROP], now("08:00"))
        assert [(i["title"], i["start"]) for i in found] == [
            ("Torrisi releases tables at 10:00am", 600), ("Matinee", 840), ("Dinner at Lilia", 1200),
            ("Cooking Leftovers", None)]
        # The meal to cook has no clock, so when the day ends is not known (it was 1200 + 105 before
        # untimed plans stopped counting as passed).
        assert tb.last_item_end(found) is None
        timed = [i for i in found if i["start"] is not None]
        assert tb.last_item_end(timed) == 1200 + 105

    def test_an_untimed_dinner_does_not_bring_evening_on_in_the_morning(self):
        """The review's case: coffee at 9, dinner booked with no time yet, 11:05am."""
        from server import today_mode

        at = now("11:05")
        found = tb.items(a_day(night={**LILIA, "time": None}, saved=[{"title": "Coffee", "time": "9:00am"}]), [], at)
        assert tb.last_item_end(found) is None
        assert today_mode.choose(at, {"last_item_end": tb.last_item_end(found)})["id"] == "day"
        # Once the dinner has a time, its end is the day's end again.
        timed = tb.items(a_day(night={**LILIA, "time": "7:30 PM"}, saved=[{"title": "Coffee", "time": "9:00am"}]),
                         [], at)
        assert tb.last_item_end(timed) == 19 * 60 + 30 + tb.DINNER_MINUTES

    def test_a_morning_drop_alone_does_not_end_the_day(self):
        at = now("11:01")
        found = tb.items({}, [{"at": at.replace(hour=10, minute=0).isoformat(), "title": "Carbone releases"}], at)
        assert found and tb.last_item_end(found) is None

    def test_the_next_item_and_its_countdown(self):
        found = tb.items(a_day(saved=[{"title": "Matinee", "time": "14:00"}]), [], now("12:30"))
        assert tb.next_item(found, 12 * 60 + 30)["countdown"] == "in 1 hr 30 min"
        lead = tb.lead("day", now=now("12:30"), today_items=found, drop=None, day={}, missing_today=None,
                       tomorrow_items=[])
        assert lead["title"] == "Matinee" and lead["facts"] == "2:00pm · in 1 hr 30 min"

    def test_with_nothing_timed_ahead_the_day_leads_with_the_untimed_plan(self):
        found = tb.items(a_day(night={**LILIA, "time": None}), [], now("13:00"))
        lead = tb.lead("day", now=now("13:00"), today_items=found, drop=None, day={}, missing_today=None,
                       tomorrow_items=[])
        assert (lead["eyebrow"], lead["title"]) == ("Later today", "Dinner at Lilia")

    @pytest.mark.parametrize("mode", ["day", "evening"])
    def test_with_nothing_planned_there_is_no_lead_card(self, mode):
        assert tb.lead(mode, now=now("18:00"), today_items=[], drop=None, day={}, missing_today=None,
                       tomorrow_items=[]) is None

    def test_release_leads_with_the_countdown(self):
        lead = tb.lead("release", now=now("09:35"), today_items=[], drop=DROP, day={}, missing_today=None,
                       tomorrow_items=[])
        assert lead["facts"] == "10:00am · in 25 min" and lead["action"]["label"] == "Open Drop mode"

    def test_evening_leads_with_tonights_meal_and_whats_missing(self):
        lead = tb.lead("evening", now=now("18:00"), today_items=[], drop=None,
                       day=a_day(meals=[{"title": "Short ribs"}]),
                       missing_today={"items": [{"item": "thyme", "forMeals": ["Short ribs"]}]}, tomorrow_items=[])
        assert lead["title"] == "Cooking Short ribs" and lead["missing"] == ["thyme"]

    def test_the_end_card_previews_tomorrow(self):
        preview = tb.tomorrow_preview(a_day(night={**LILIA, "date": "2026-11-15"},
                                            saved=[{"title": "Jazz", "time": "21:00"}]), TOMORROW)
        assert preview["title"] == "That's it for today"
        assert preview["label"] == "Tomorrow, Sun Nov 15"
        assert preview["lines"] == ["Dinner 8:00pm at Lilia", "Jazz · 9:00pm"]
        assert tb.tomorrow_preview({}, TOMORROW)["lines"] == ["Nothing planned here yet"]
        busy = {"dining": {"planned": None, "block": {"type": "busy", "label": "Dentist"}}}
        assert tb.tomorrow_preview(busy, TOMORROW)["lines"] == ["Busy in the evening"]

    @pytest.mark.parametrize("today, tomorrow, quiet", [
        ({}, {}, True),
        (a_day(night=LILIA), {}, False),
        ({}, a_day(meals=[{"title": "Short ribs"}]), False),
        ({}, a_day(saved=[{"title": "Matinee", "time": "14:00"}]), False),
        ({}, {"errors": {"kitchen": "locked"}}, False),        # not read is not nothing
    ])
    def test_the_shutdown_is_quiet_only_with_nothing_either_day(self, today, tomorrow, quiet):
        at = now("18:00")
        ahead = tb.items(tomorrow, [], at)
        out = tb.shutdown(minute=18 * 60, today_items=tb.items(today, [DROP], at), brief={"total": 2, "handled_count": 1},
                          tomorrow=tomorrow, tomorrow_items=ahead, missing_tomorrow=None, list_exists=True, done_at=None)
        assert out["quiet"] is quiet
        if not tomorrow.get("errors"):
            assert tb.wrap_up_due(tb.items(today, [DROP], at), ahead) is not quiet

    def test_the_shutdown_walks_its_steps(self):
        tomorrow = a_day(meals=[{"title": "Short ribs"}], saved=[{"title": "Yoga", "time": "8:00 AM"}])
        out = tb.shutdown(
            minute=23 * 60, today_items=tb.items(a_day(night={**LILIA, "status": "confirmed"}), [DROP], now("23:00")),
            brief={"total": 4, "handled_count": 3}, tomorrow=tomorrow,
            tomorrow_items=tb.items(tomorrow, [], now("21:00")),
            missing_tomorrow={"items": [{"item": "thyme", "forMeals": ["Short ribs"]}]}, list_exists=True, done_at=None)
        assert out["happened"] == ["Brief · 3 of 4 handled", "Dinner at Lilia"]
        assert out["dinner"]["missing"] == ["thyme"] and out["dinner"]["list"] == "on"
        assert out["first"] == {"title": "Yoga", "time": "8:00am", "href": "/city"}
        assert out["done"] is False

    @pytest.mark.parametrize("clock,happened,planned", [
        ("18:30", ["Yoga"], ["Jazz · 8:00pm", "Cooking Short ribs"]),
        ("20:15", ["Yoga"], ["Jazz · 8:00pm", "Cooking Short ribs"]),    # under way is not over
        ("23:30", ["Yoga", "Jazz"], ["Cooking Short ribs"]),             # nothing says dinner was cooked
    ])
    def test_only_a_plan_that_has_ended_has_happened(self, clock, happened, planned):
        day = a_day(meals=[{"title": "Short ribs"}], saved=[{"title": "Yoga", "time": "8:00 AM"},
                                                            {"title": "Jazz", "time": "8:00 PM"}])
        at = now(clock)
        out = tb.shutdown(minute=at.hour * 60 + at.minute, today_items=tb.items(day, [DROP], at), brief={},
                          tomorrow=None, tomorrow_items=[], missing_tomorrow=None, list_exists=True, done_at=None)
        assert out["happened"] == happened and out["planned"] == planned

    def test_an_evening_with_everything_ahead_does_not_say_nothing_was_fixed(self):
        out = tb.shutdown(minute=18 * 60, today_items=tb.items(a_day(night=LILIA), [], now("18:00")), brief={},
                          tomorrow=None, tomorrow_items=[], missing_tomorrow=None, list_exists=True, done_at=None)
        assert out["happened"] == ["Nothing yet"] and out["planned"] == ["Dinner at Lilia · 8:00pm"]

    def test_tomorrows_unconfirmed_table_can_be_confirmed(self):
        out = tb.shutdown(minute=21 * 60, today_items=[], brief={}, tomorrow=a_day(night={**LILIA, "date": "2026-11-15"}),
                          tomorrow_items=[], missing_tomorrow=None, list_exists=True, done_at="2026-11-15T02:00:00+00:00")
        assert out["dinner"]["can_confirm"] is True and out["dinner"]["time"] == "8:00pm"
        assert out["done"] is True

    @pytest.mark.parametrize("text,expected", [("7:30pm", 1170), ("7:30 PM", 1170), ("19:30", 1170), ("8pm", 1200),
                                               ("", None), ("Late", None), ("25:00", None)])
    def test_reading_a_clock(self, text, expected):
        assert tb.start_minutes(text) == expected


# ── The store ────────────────────────────────────────────────────────────────


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    return today_store


class TestTheStore:
    def test_a_card_done_and_undone(self, store):
        row = store.triage("owner", "2026-11-14", "confirm:7", "done", kind="confirm", headline="Tonight at Lilia")
        assert row["action"] == "done" and row["headline"] == "Tonight at Lilia"
        assert [r["card_id"] for r in store.recent("owner", DAY)] == ["confirm:7"]
        assert store.undo("owner", "2026-11-14", "confirm:7") is True
        assert store.recent("owner", DAY) == []

    def test_a_second_action_replaces_the_first(self, store):
        store.triage("owner", "2026-11-14", "c1", "done")
        store.triage("owner", "2026-11-14", "c1", "less", reason="wrong-time", kind="release")
        (row,) = store.log("owner")
        assert row["action"] == "less" and row["reason_label"] == "Wrong time"

    def test_less_like_this_needs_one_of_the_four_reasons(self, store):
        with pytest.raises(store.TodayError):
            store.triage("owner", "2026-11-14", "c1", "less")
        with pytest.raises(store.TodayError):
            store.triage("owner", "2026-11-14", "c1", "less", reason="meh")
        assert set(store.REASONS.values()) == {"Not relevant", "Already knew", "Wrong info", "Wrong time"}

    def test_bad_input_is_refused(self, store):
        for bad in [dict(day="soon"), dict(day="2026-13-01"), dict(card_id=""), dict(card_id="a b"),
                    dict(action="snooze"), dict(kind="Bad Kind!")]:
            args = {"day": "2026-11-14", "card_id": "c1", "action": "done", "kind": ""}
            args.update(bad)
            with pytest.raises(store.TodayError):
                store.triage("owner", args["day"], args["card_id"], args["action"], kind=args["kind"])
        with pytest.raises(store.TodayError):
            store.triage("widget", "2026-11-14", "c1", "done")

    def test_each_person_keeps_their_own_and_deletes_only_their_own(self, store):
        mine = store.triage("owner", "2026-11-14", "c1", "less", reason="not-relevant")
        hers = store.triage("partner", "2026-11-14", "c1", "dismiss")
        assert [r["action"] for r in store.log("owner")] == ["less"]
        assert [r["action"] for r in store.log("partner")] == ["dismiss"]
        assert store.forget("partner", mine["id"]) is False
        assert store.forget("owner", mine["id"]) is True and store.log("owner") == []
        assert store.log("partner")[0]["id"] == hers["id"]

    def test_the_mode_tap_and_the_shutdown(self, store):
        assert store.day_state("owner", "2026-11-14") == {"mode": None, "shutdown_at": None}
        store.set_mode("owner", "2026-11-14", "day", ["evening", "day"])
        with pytest.raises(store.TodayError):
            store.set_mode("owner", "2026-11-14", "party", ["evening", "day"])
        assert store.set_shutdown("owner", "2026-11-14", True)["shutdown_at"]
        # "Done for the day" lets go of the mode tapped at noon, and one tapped after it holds.
        assert store.day_state("owner", "2026-11-14")["mode"] is None
        store.set_mode("owner", "2026-11-14", "evening", ["evening", "day"])
        assert store.day_state("owner", "2026-11-14")["mode"] == "evening"
        assert store.ever_shut_down("owner", "2026-11-15") and not store.ever_shut_down("owner", "2026-11-14")
        assert not store.ever_shut_down("partner", "2026-11-15")
        assert store.set_shutdown("owner", "2026-11-14", False)["shutdown_at"] is None


class TestAReleaseOpensDropMode:
    """Every way in from Today goes where the push goes. The lead card opened
    the tracker and the hero opened Today itself, in the last 15 minutes
    before a release (Dec 23)."""

    HREF = "/dining#board?drop=3"
    LINKED = {**DROP, "actions": [{"label": "Book", "href": HREF}]}

    def test_the_card_the_lead_and_the_agenda(self):
        (c,) = build(attention={"items": [self.LINKED]}, minute=9 * 60 + 50)
        lead = tb.lead("release", now=now("09:50"), today_items=[], drop=self.LINKED, day={}, missing_today=None,
                       tomorrow_items=[])
        (row,) = tb.items({}, [self.LINKED], now("09:50"))
        assert c["action"]["href"] == lead["action"]["href"] == row["href"] == self.HREF

    def test_one_without_a_link_opens_the_board(self):
        lead = tb.lead("release", now=now("09:50"), today_items=[], drop=DROP, day={}, missing_today=None,
                       tomorrow_items=[])
        assert lead["action"]["href"] == "/dining#board"


class TestAReleaseWhileAway:
    """A New York drop on a trip's clock: Today counted it down five hours
    early in Lisbon, and not at the real moment (Dec 23)."""

    LISBON = timezone(timedelta(0))

    def lisbon(self, hhmm):
        h, m = map(int, hhmm.split(":"))
        return datetime(2026, 11, 14, h, m, tzinfo=self.LISBON)

    def test_the_mode_the_card_and_the_agenda_use_the_real_moment(self):
        from server import today_mode

        assert today_mode.next_release(self.lisbon("09:30"), [DROP]) is None
        assert today_mode.next_release(self.lisbon("14:40"), [DROP])[0] == 20
        (row,) = tb.items({}, [DROP], self.lisbon("14:40"))
        assert row["start"] == 15 * 60
        lead = tb.lead("release", now=self.lisbon("14:40"), today_items=[], drop=DROP, day={}, missing_today=None,
                       tomorrow_items=[])
        assert lead["facts"] == "3:00pm here · in 20 min"
        (c,) = tb.candidates(today=DAY, minute=14 * 60 + 40, day=a_day(), attention={"items": [DROP]}, built={},
                             missing_today=None, upcoming_nights=[], upcoming_saved=[], shutdown_skipped=False,
                             zone=self.LISBON)
        assert c["facts"] == "3:00pm here · in 20 min"


class TestAReleaseAfterMidnight:
    MIDNIGHT = {**DROP, "id": "drop:3:m", "title": "Torrisi releases tables tonight at 12:00am (midnight)",
                "at": "2026-11-15T00:00:00-05:00"}

    def test_it_is_last_tonight_and_counted_down_across_midnight(self):
        found = tb.items(a_day(night=LILIA), [self.MIDNIGHT], now("23:40"))
        assert [i["start"] for i in found] == [20 * 60, 1440]
        assert tb.next_item(found, 23 * 60 + 40)["countdown"] == "in 20 min"
        (c,) = [c for c in build(attention={"items": [self.MIDNIGHT]}, minute=23 * 60 + 40) if c["kind"] == "release"]
        assert "in 20 min" in c["facts"]

    def test_the_one_at_nine_is_tomorrows(self):
        assert tb.items(a_day(), [{**DROP, "at": "2026-11-15T09:00:00-05:00"}], now("23:40")) == []


class TestTheBriefEnds:
    """The slots filled again behind each card, so nine things due were three cards three times over."""

    def cards(self, n, score=50, slot="top", kind="money"):
        return [{"id": "c{}".format(i), "kind": kind, "slot": slot, "score": score - i, "headline": str(i)} for i in range(n)]

    def done(self, *ids, kind="money"):
        return [{"card_id": i, "day": DAY.isoformat(), "action": "done", "kind": kind, "headline": i, "reason": None}
                for i in ids]

    def test_handling_one_does_not_bring_another(self):
        cards = self.cards(9)
        shown = [c["id"] for c in tb.triaged(cards, [], DAY)["top"]]
        assert len(shown) == tb.TOP
        assert [c["id"] for c in tb.triaged(cards, self.done(shown[0]), DAY)["top"]] == shown[1:]
        assert tb.triaged(cards, self.done(*shown), DAY)["top"] == []

    def test_one_whose_card_is_gone_since_still_counts(self):
        assert len(tb.triaged(self.cards(9), self.done("confirm:7"), DAY)["top"]) == tb.TOP - 1

    def test_what_needs_you_now_still_gets_in(self):
        cards = self.cards(9)
        shown = [c["id"] for c in tb.triaged(cards, [], DAY)["top"]]
        now_card = {**cards[0], "id": "now", "score": tb.URGENT}
        assert [c["id"] for c in tb.triaged([now_card, *cards], self.done(*shown), DAY)["top"]] == ["now"]
